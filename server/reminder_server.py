"""Reminder light server: implements the REST contract in docs/api.md.

Python 3.10+ standard library only (http.server + sqlite3). No dependencies.

Configuration (environment variables):

    DEVICE_TOKEN   required, the token the device sends
    ADMIN_TOKEN    required, the token the scheduler / web app sends
    DB_PATH        SQLite file, default "reminder_light.db" next to this script
    HOST           bind address, default "127.0.0.1"
    PORT           bind port, default 8080

Serve it over HTTPS with a reverse proxy or tunnel in front; this process speaks
plain HTTP. See docs/server.md.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import re
import sqlite3
import sys
import threading
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VALID_STATES = ("off", "red", "green")
# The device's JSON helper cannot handle escaped quotes; keep ids simple.
REMINDER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_BODY_BYTES = 4096
MAX_COMPLETIONS_LIMIT = 500

log = logging.getLogger("reminder_server")

SCHEMA = """
CREATE TABLE IF NOT EXISTS light (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    state       TEXT NOT NULL,
    reminder_id TEXT,
    occurrence  INTEGER NOT NULL,   -- bumped each time PUT sets the light red
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS completions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    reminder_id  TEXT NOT NULL,     -- "" when the server gave the device no id
    occurrence   INTEGER NOT NULL,
    source       TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    UNIQUE (reminder_id, occurrence)
);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class Store:
    """State and completions in SQLite. One lock serializes all access."""

    def __init__(self, path: str):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.executescript(SCHEMA)
            self._db.execute(
                "INSERT OR IGNORE INTO light (id, state, reminder_id, occurrence, updated_at)"
                " VALUES (1, 'off', NULL, 0, ?)",
                (utc_now(),),
            )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _light(self) -> sqlite3.Row:
        return self._db.execute("SELECT * FROM light WHERE id = 1").fetchone()

    def get_light(self) -> dict:
        with self._lock:
            row = self._light()
        return {"state": row["state"], "reminder_id": row["reminder_id"]}

    def set_light(self, state: str, reminder_id: str | None) -> dict:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._light()
                # A new occurrence starts each time the light turns red for a reminder.
                # Re-sending the same red reminder while it is already red does not.
                already = row["state"] == "red" and row["reminder_id"] == reminder_id
                occurrence = row["occurrence"] + (1 if state == "red" and not already else 0)
                self._db.execute(
                    "UPDATE light SET state = ?, reminder_id = ?, occurrence = ?, updated_at = ?"
                    " WHERE id = 1",
                    (state, reminder_id, occurrence, utc_now()),
                )
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return {"state": state, "reminder_id": reminder_id}

    def add_completion(self, reminder_id: str, source: str) -> tuple[bool, dict]:
        """Record a completion. Returns (created, record).

        A completion counts once per occurrence of a reminder: the first one for the
        current occurrence is recorded, repeats (device retries) are not. If it matches
        the reminder the light is showing red, the light turns green.
        """
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                light = self._light()
                current_id = light["reminder_id"] or ""
                occurrence = light["occurrence"]
                if reminder_id != current_id:
                    # Not the reminder on the light now (a late retry, or a stale id).
                    # Attach it to that reminder's latest recorded occurrence, if any,
                    # so a late retry is still a duplicate.
                    prev = self._db.execute(
                        "SELECT MAX(occurrence) AS o FROM completions WHERE reminder_id = ?",
                        (reminder_id,),
                    ).fetchone()["o"]
                    if prev is not None:
                        occurrence = prev
                existing = self._db.execute(
                    "SELECT * FROM completions WHERE reminder_id = ? AND occurrence = ?",
                    (reminder_id, occurrence),
                ).fetchone()
                if existing is not None:
                    self._db.execute("COMMIT")
                    return False, _completion_dict(existing)
                now = utc_now()
                cur = self._db.execute(
                    "INSERT INTO completions (reminder_id, occurrence, source, completed_at)"
                    " VALUES (?, ?, ?, ?)",
                    (reminder_id, occurrence, source, now),
                )
                if light["state"] == "red" and reminder_id == current_id:
                    self._db.execute(
                        "UPDATE light SET state = 'green', updated_at = ? WHERE id = 1", (now,)
                    )
                record = self._db.execute(
                    "SELECT * FROM completions WHERE id = ?", (cur.lastrowid,)
                ).fetchone()
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return True, _completion_dict(record)

    def list_completions(self, limit: int) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM completions ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_completion_dict(r) for r in rows]


def _completion_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "reminder_id": row["reminder_id"],
        "source": row["source"],
        "completed_at": row["completed_at"],
    }


def _check_reminder_id(value, allow_empty: bool) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ApiError(HTTPStatus.BAD_REQUEST, "reminder_id must be a string or null")
    if value == "" and allow_empty:
        return ""
    if not REMINDER_ID_RE.match(value):
        raise ApiError(
            HTTPStatus.BAD_REQUEST,
            "reminder_id must be 1-64 characters: letters, digits, '-' or '_'",
        )
    return value


class Handler(BaseHTTPRequestHandler):
    server_version = "ReminderLight/1.0"
    protocol_version = "HTTP/1.1"

    # Set on the server object by make_server().
    @property
    def store(self) -> Store:
        return self.server.store  # type: ignore[attr-defined]

    # ---- plumbing -------------------------------------------------------

    def log_message(self, fmt, *args):  # route http.server logs through logging
        log.info("%s %s", self.address_string(), fmt % args)

    def _send_json(self, status: HTTPStatus, payload) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _role(self) -> str:
        """Return 'admin' or 'device', or raise 401."""
        header = self.headers.get("Authorization", "")
        scheme, _, token = header.partition(" ")
        token = token.strip()
        if scheme.lower() == "bearer" and token:
            # Compare against both tokens every time (constant-time, no early exit).
            is_admin = hmac.compare_digest(token.encode(), self.server.admin_token)  # type: ignore[attr-defined]
            is_device = hmac.compare_digest(token.encode(), self.server.device_token)  # type: ignore[attr-defined]
            if is_admin:
                return "admin"
            if is_device:
                return "device"
        raise ApiError(HTTPStatus.UNAUTHORIZED, "missing or invalid token")

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ApiError(HTTPStatus.BAD_REQUEST, "invalid Content-Length")
        if length <= 0:
            raise ApiError(HTTPStatus.BAD_REQUEST, "body required")
        if length > MAX_BODY_BYTES:
            raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "body too large")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(HTTPStatus.BAD_REQUEST, "body must be JSON")
        if not isinstance(data, dict):
            raise ApiError(HTTPStatus.BAD_REQUEST, "body must be a JSON object")
        return data

    def _dispatch(self, method: str) -> None:
        path, _, query = self.path.partition("?")
        routes = {
            "/api/light": {"GET": self._get_light, "PUT": self._put_light},
            "/api/completions": {"POST": self._post_completion, "GET": self._get_completions},
        }
        try:
            methods = routes.get(path.rstrip("/") or "/")
            if methods is None:
                raise ApiError(HTTPStatus.NOT_FOUND, "not found")
            handler = methods.get(method)
            if handler is None:
                raise ApiError(HTTPStatus.METHOD_NOT_ALLOWED, "method not allowed")
            handler(query)
        except ApiError as e:
            # The body may be unread; close so leftovers cannot corrupt a kept-alive
            # connection's next request.
            self.close_connection = True
            self._send_json(e.status, {"error": e.message})
        except Exception:
            log.exception("%s %s failed", method, self.path)
            self.close_connection = True
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "internal error"})

    def do_GET(self):
        self._dispatch("GET")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def do_PATCH(self):
        self._dispatch("PATCH")

    # ---- endpoints ------------------------------------------------------

    def _get_light(self, _query: str) -> None:
        self._role()
        self._send_json(HTTPStatus.OK, self.store.get_light())

    def _put_light(self, _query: str) -> None:
        if self._role() != "admin":
            raise ApiError(HTTPStatus.FORBIDDEN, "admin token required")
        data = self._read_json()
        state = data.get("state")
        if not isinstance(state, str) or state.lower() not in VALID_STATES:
            raise ApiError(HTTPStatus.BAD_REQUEST, "state must be 'off', 'red' or 'green'")
        reminder_id = _check_reminder_id(data.get("reminder_id"), allow_empty=False)
        result = self.store.set_light(state.lower(), reminder_id)
        log.info("light set to %s (reminder_id=%s)", result["state"], reminder_id)
        self._send_json(HTTPStatus.OK, result)

    def _post_completion(self, _query: str) -> None:
        self._role()
        data = self._read_json()
        if "reminder_id" not in data:
            raise ApiError(HTTPStatus.BAD_REQUEST, "reminder_id is required (may be \"\")")
        reminder_id = _check_reminder_id(data["reminder_id"], allow_empty=True)
        if reminder_id is None:
            reminder_id = ""
        source = data.get("source", "button")
        if not isinstance(source, str) or not 1 <= len(source) <= 32:
            raise ApiError(HTTPStatus.BAD_REQUEST, "source must be a short string")
        created, record = self.store.add_completion(reminder_id, source)
        log.info(
            "completion %s for reminder_id=%r", "recorded" if created else "duplicate", reminder_id
        )
        self._send_json(HTTPStatus.CREATED if created else HTTPStatus.OK, record)

    def _get_completions(self, query: str) -> None:
        if self._role() != "admin":
            raise ApiError(HTTPStatus.FORBIDDEN, "admin token required")
        limit = 50
        for part in query.split("&"):
            key, _, value = part.partition("=")
            if key == "limit":
                try:
                    limit = int(value)
                except ValueError:
                    raise ApiError(HTTPStatus.BAD_REQUEST, "limit must be an integer")
        if not 1 <= limit <= MAX_COMPLETIONS_LIMIT:
            raise ApiError(HTTPStatus.BAD_REQUEST, f"limit must be 1-{MAX_COMPLETIONS_LIMIT}")
        self._send_json(HTTPStatus.OK, {"completions": self.store.list_completions(limit)})


def make_server(host: str, port: int, device_token: str, admin_token: str, db_path: str):
    if not device_token or not admin_token:
        raise ValueError("DEVICE_TOKEN and ADMIN_TOKEN must both be set")
    if device_token == admin_token:
        raise ValueError("DEVICE_TOKEN and ADMIN_TOKEN must differ")
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    httpd.store = Store(db_path)  # type: ignore[attr-defined]
    httpd.device_token = device_token.encode()  # type: ignore[attr-defined]
    httpd.admin_token = admin_token.encode()  # type: ignore[attr-defined]
    return httpd


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    db_path = os.environ.get("DB_PATH", str(Path(__file__).with_name("reminder_light.db")))
    try:
        httpd = make_server(
            host, port, os.environ.get("DEVICE_TOKEN", ""), os.environ.get("ADMIN_TOKEN", ""), db_path
        )
    except ValueError as e:
        log.error("%s", e)
        return 2
    log.info("listening on http://%s:%d (db: %s)", host, port, db_path)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        httpd.store.close()  # type: ignore[attr-defined]
    return 0


if __name__ == "__main__":
    sys.exit(main())
