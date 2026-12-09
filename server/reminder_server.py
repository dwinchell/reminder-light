"""Reminder light server: implements the reminders API (docs/api-v2.md, docs/openapi.yaml).

Python 3.10+ standard library only (http.server + sqlite3 + zoneinfo). No dependencies.
The time zone database must be installed (it is on Linux and macOS; on Windows run
`pip install tzdata`).

Configuration (environment variables):

    ADMIN_TOKEN       required, the token for scripts, curl and setup
    ENROLLMENT_TOKEN  required, the shared token built into the light firmware
    APP_PASSWORD      required, the password apps log in with (POST /api/sessions)
    DB_PATH           SQLite file, default "reminder_light.db" next to this script
    VAPID_PRIVATE_KEY optional, PEM P-256 private key; turns on Web Push (needs the
                      openssl command). Without it, push is off and GET /api/push/key
                      answers 503
    VAPID_SUBJECT     required with VAPID_PRIVATE_KEY: https://<your domain>
    HOST              bind address, default "127.0.0.1"
    PORT              bind port, default 8080

Serve it over HTTPS with a reverse proxy or tunnel in front; this process speaks
plain HTTP. See docs/server.md.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import base64
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_BODY_BYTES = 4096
MAX_EVENTS_LIMIT = 500
DEFAULT_TIMEZONE = "America/New_York"
TICK_SECONDS = 10                 # how often the scheduler checks window boundaries
LOGIN_MAX_FAILURES = 5            # wrong passwords allowed per LOGIN_WINDOW_SECONDS
LOGIN_WINDOW_SECONDS = 15 * 60
PUSH_TTL_SECONDS = 3600           # docs/api-v2.md, "Push notifications"
PUSH_RETRY_SECONDS = 60
PUSH_TIMEOUT_SECONDS = 10
VAPID_JWT_SECONDS = 12 * 3600

REMINDER_ID_RE = re.compile(r"^rem-[0-9a-f]{8}$")
LIGHT_ID_RE = re.compile(r"^rl-[0-9a-f]{12}$")
DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
EVENT_TYPES = ("activation", "confirmation", "missed")
PUSH_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+=*$")

# Endpoints each token kind may call. Enrollment may only claim.
LIGHT_ALLOWED = {"status", "confirm", "list_reminders", "get_reminder"}

log = logging.getLogger("reminder_server")

SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    description  TEXT NOT NULL,
    enabled      INTEGER NOT NULL,
    begin_time   TEXT NOT NULL,      -- local HH:MM in timezone
    end_time     TEXT NOT NULL,
    timezone     TEXT NOT NULL,
    state        TEXT NOT NULL,      -- waiting / firing / confirmed
    window_end   TEXT,               -- UTC end of the window while firing or confirmed
    checked_at   TEXT NOT NULL,      -- UTC; only windows opening after this can fire
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    reminder_id  TEXT NOT NULL,      -- kept after the reminder is deleted
    type         TEXT NOT NULL,
    occurred_at  TEXT NOT NULL,
    device_id    TEXT                -- set on confirmation only
);
CREATE INDEX IF NOT EXISTS events_occurred ON events (occurred_at);
CREATE TABLE IF NOT EXISTS devices (
    id              TEXT PRIMARY KEY,
    kind            TEXT NOT NULL,   -- light / app
    name            TEXT,
    status          TEXT NOT NULL,   -- pending / approved
    token_hash      TEXT UNIQUE,     -- SHA-256 of the token; NULL until issued
    token_delivered INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    last_seen_at    TEXT
);
"""

# Columns added after the first release; added to older databases at start.
DEVICE_PUSH_COLUMNS = ("push_endpoint", "push_p256dh", "push_auth")


# ---- time helpers ---------------------------------------------------------


def fmt_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(text: str) -> datetime:
    """Parse an ISO 8601 time with an offset (Z allowed). Raises ValueError."""
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("time zone offset required")
    return dt.astimezone(timezone.utc)


def system_clock() -> datetime:
    return datetime.now(timezone.utc)


def _local(d: date, hhmm: str, tz: ZoneInfo) -> datetime:
    hour, minute = int(hhmm[:2]), int(hhmm[3:])
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=tz).astimezone(timezone.utc)


def latest_window(begin: str, end: str, tz_name: str, now: datetime) -> tuple[datetime, datetime]:
    """The most recent daily window (UTC start, UTC end) that started at or before now.

    The window includes its start and excludes its end. A window whose end_time is
    earlier than its begin_time ends on the next local day.
    """
    tz = ZoneInfo(tz_name)
    today = now.astimezone(tz).date()
    best = None
    for d in (today, today - timedelta(days=1)):
        start = _local(d, begin, tz)
        if start <= now:
            best = (d, start)
            break
    if best is None:  # cannot happen for a valid HH:MM, but be safe
        d = today - timedelta(days=2)
        best = (d, _local(d, begin, tz))
    d, start = best
    end_day = d if end > begin else d + timedelta(days=1)
    return start, _local(end_day, end, tz)


# ---- storage --------------------------------------------------------------


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    """Reminders, events and devices in SQLite. One lock serializes all access.

    Reminder states move only in tick(), which runs before every request and every
    TICK_SECONDS from the scheduler thread, and in the explicit calls (confirm, edits).
    """

    def __init__(self, path: str, clock: Callable[[], datetime] = system_clock):
        self._lock = threading.RLock()
        self._clock = clock
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        # Called (outside the lock) whenever the set of firing reminders changes.
        self.on_firing_change: Callable[[], None] = lambda: None
        with self._lock:
            self._db.executescript(SCHEMA)
            columns = {r["name"] for r in self._db.execute("PRAGMA table_info(devices)")}
            for column in DEVICE_PUSH_COLUMNS:
                if column not in columns:
                    self._db.execute(f"ALTER TABLE devices ADD COLUMN {column} TEXT")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def now(self) -> datetime:
        # Whole seconds, so stored times and comparisons agree.
        return self._clock().astimezone(timezone.utc).replace(microsecond=0)

    def _tx(self):
        store = self

        class _Tx:
            def __enter__(self):
                store._lock.acquire()
                store._db.execute("BEGIN IMMEDIATE")
                return store._db

            def __exit__(self, exc_type, exc, tb):
                try:
                    store._db.execute("ROLLBACK" if exc_type else "COMMIT")
                finally:
                    store._lock.release()
                return False

        return _Tx()

    @staticmethod
    def _firing(db) -> set[str]:
        return {r["id"] for r in db.execute("SELECT id FROM reminders WHERE state = 'firing'")}

    def _notify_if(self, changed: bool) -> None:
        if changed:
            try:
                self.on_firing_change()
            except Exception:
                log.exception("firing change hook failed")

    # ---- scheduler ----------------------------------------------------

    def tick(self) -> None:
        """Apply window boundaries up to now: activation and missed events."""
        now = self.now()
        now_s = fmt_utc(now)
        with self._tx() as db:
            before = self._firing(db)
            rows = db.execute("SELECT * FROM reminders WHERE enabled = 1").fetchall()
            for r in rows:
                state, window_end = r["state"], r["window_end"]
                if state in ("firing", "confirmed") and window_end <= now_s:
                    if state == "firing":
                        self._event(db, r["id"], "missed", window_end, None)
                        log.info("reminder %s missed", r["id"])
                    state, window_end = "waiting", None
                if state == "waiting":
                    start, end = latest_window(r["begin_time"], r["end_time"], r["timezone"], now)
                    start_s, end_s = fmt_utc(start), fmt_utc(end)
                    # Fire only for a window that opened since the last check and is
                    # still open. Windows that opened and closed while the server was
                    # down are skipped (docs/api-v2.md, "Not covered yet").
                    if start_s > r["checked_at"] and now_s < end_s:
                        self._event(db, r["id"], "activation", start_s, None)
                        log.info("reminder %s firing", r["id"])
                        state, window_end = "firing", end_s
                db.execute(
                    "UPDATE reminders SET state = ?, window_end = ?, checked_at = ? WHERE id = ?",
                    (state, window_end, now_s, r["id"]),
                )
            changed = self._firing(db) != before
        self._notify_if(changed)

    @staticmethod
    def _event(db, reminder_id: str, type_: str, occurred_at: str, device_id: str | None) -> None:
        db.execute(
            "INSERT INTO events (reminder_id, type, occurred_at, device_id) VALUES (?, ?, ?, ?)",
            (reminder_id, type_, occurred_at, device_id),
        )

    # ---- status and confirmation --------------------------------------

    def status(self) -> str:
        self.tick()
        now = self.now()
        with self._lock:
            rows = self._db.execute("SELECT * FROM reminders").fetchall()
        reminders = [self._reminder_dict(r, now) for r in rows]
        if any(r["state"] == "firing" for r in reminders):
            return "firing"
        if any(r["active"] and r["state"] == "confirmed" for r in reminders):
            return "confirmed"
        return "waiting"

    def confirm_all(self, device_id: str) -> int:
        self.tick()
        now_s = fmt_utc(self.now())
        with self._tx() as db:
            ids = [r["id"] for r in db.execute("SELECT id FROM reminders WHERE state = 'firing'")]
            for rid in ids:
                db.execute("UPDATE reminders SET state = 'confirmed' WHERE id = ?", (rid,))
                self._event(db, rid, "confirmation", now_s, device_id)
        if ids:
            log.info("confirmed %s by %s", ", ".join(ids), device_id)
        self._notify_if(bool(ids))
        return len(ids)

    # ---- reminders ----------------------------------------------------

    def _reminder_dict(self, r: sqlite3.Row, now: datetime) -> dict:
        active = False
        if r["enabled"]:
            start, end = latest_window(r["begin_time"], r["end_time"], r["timezone"], now)
            active = start <= now < end
        return {
            "id": r["id"],
            "name": r["name"],
            "description": r["description"],
            "enabled": bool(r["enabled"]),
            "begin_time": r["begin_time"],
            "end_time": r["end_time"],
            "timezone": r["timezone"],
            "active": active,
            "state": r["state"],
        }

    def list_reminders(self) -> list[dict]:
        self.tick()
        now = self.now()
        with self._lock:
            rows = self._db.execute("SELECT * FROM reminders ORDER BY begin_time, id").fetchall()
        return [self._reminder_dict(r, now) for r in rows]

    def get_reminder(self, reminder_id: str) -> dict | None:
        self.tick()
        now = self.now()
        with self._lock:
            row = self._db.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        return None if row is None else self._reminder_dict(row, now)

    def create_reminder(self, fields: dict) -> dict:
        self.tick()
        now = self.now()
        now_s = fmt_utc(now)
        with self._tx() as db:
            while True:
                rid = "rem-" + secrets.token_hex(4)
                if db.execute("SELECT 1 FROM reminders WHERE id = ?", (rid,)).fetchone() is None:
                    break
            # checked_at = now: a reminder created mid-window waits for its next window.
            db.execute(
                "INSERT INTO reminders (id, name, description, enabled, begin_time, end_time,"
                " timezone, state, window_end, checked_at, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 'waiting', NULL, ?, ?)",
                (rid, fields["name"], fields["description"], int(fields["enabled"]),
                 fields["begin_time"], fields["end_time"], fields["timezone"], now_s, now_s),
            )
            row = db.execute("SELECT * FROM reminders WHERE id = ?", (rid,)).fetchone()
        return self._reminder_dict(row, now)

    def update_reminder(self, reminder_id: str, changes: dict) -> dict | None:
        """Apply a partial update. Never writes events (docs/api-v2.md, "Edits")."""
        self.tick()
        now = self.now()
        now_s = fmt_utc(now)
        with self._tx() as db:
            row = db.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
            if row is None:
                return None
            merged = dict(row)
            merged.update(changes)
            if "enabled" in changes:
                merged["enabled"] = int(changes["enabled"])
            if merged["begin_time"] == merged["end_time"]:
                raise ApiError(HTTPStatus.BAD_REQUEST, "begin_time must differ from end_time")
            state, window_end = row["state"], row["window_end"]
            if not merged["enabled"]:
                state, window_end = "waiting", None
            elif state in ("firing", "confirmed") and changes.keys() & {"begin_time", "end_time", "timezone"}:
                start, end = latest_window(merged["begin_time"], merged["end_time"], merged["timezone"], now)
                if start <= now < end:
                    window_end = fmt_utc(end)      # stays firing/confirmed, new window end
                else:
                    state, window_end = "waiting", None
            # checked_at = now: an edit or enable never makes the current window fire.
            db.execute(
                "UPDATE reminders SET name = ?, description = ?, enabled = ?, begin_time = ?,"
                " end_time = ?, timezone = ?, state = ?, window_end = ?, checked_at = ? WHERE id = ?",
                (merged["name"], merged["description"], merged["enabled"], merged["begin_time"],
                 merged["end_time"], merged["timezone"], state, window_end, now_s, reminder_id),
            )
            changed = row["state"] == "firing" and state != "firing"
            row = db.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        self._notify_if(changed)
        return self._reminder_dict(row, now)

    def delete_reminder(self, reminder_id: str) -> bool:
        with self._tx() as db:
            row = db.execute("SELECT state FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
            db.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
        self._notify_if(row is not None and row["state"] == "firing")
        return row is not None

    # ---- events -------------------------------------------------------

    def list_events(self, filters: dict, limit: int) -> list[dict]:
        self.tick()
        sql = "SELECT * FROM events WHERE 1 = 1"
        args: list = []
        for column in ("reminder_id", "type", "device_id"):
            if column in filters:
                sql += f" AND {column} = ?"
                args.append(filters[column])
        if "since" in filters:
            sql += " AND occurred_at >= ?"
            args.append(filters["since"])
        if "until" in filters:
            sql += " AND occurred_at < ?"
            args.append(filters["until"])
        with self._lock:
            if "before_id" in filters:
                ref = self._db.execute("SELECT occurred_at, id FROM events WHERE id = ?",
                                       (filters["before_id"],)).fetchone()
                if ref is None:
                    raise ApiError(HTTPStatus.BAD_REQUEST, "before_id matches no event")
                # The events listed after it: older, or as old with a smaller id.
                sql += " AND (occurred_at < ? OR (occurred_at = ? AND id < ?))"
                args += [ref["occurred_at"], ref["occurred_at"], ref["id"]]
            sql += " ORDER BY occurred_at DESC, id DESC LIMIT ?"
            args.append(limit)
            rows = self._db.execute(sql, args).fetchall()
        return [
            {"id": r["id"], "reminder_id": r["reminder_id"], "type": r["type"],
             "occurred_at": r["occurred_at"], "device_id": r["device_id"]}
            for r in rows
        ]

    # ---- devices ------------------------------------------------------

    @staticmethod
    def _device_dict(r: sqlite3.Row) -> dict:
        return {
            "id": r["id"],
            "kind": r["kind"],
            "name": r["name"],
            "status": r["status"],
            "created_at": r["created_at"],
            "last_seen_at": r["last_seen_at"],
            "push": bool(r["push_endpoint"]),
        }

    def device_for_token(self, token: str) -> dict | None:
        """Return the approved device holding this token and mark it seen, or None."""
        th = hash_token(token)
        with self._tx() as db:
            row = db.execute(
                "SELECT * FROM devices WHERE token_hash = ? AND status = 'approved'", (th,)
            ).fetchone()
            if row is None:
                return None
            db.execute("UPDATE devices SET last_seen_at = ? WHERE id = ?",
                       (fmt_utc(self.now()), row["id"]))
        return self._device_dict(row)

    def list_devices(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM devices ORDER BY created_at, id").fetchall()
        return [self._device_dict(r) for r in rows]

    def claim(self, device_id: str) -> tuple[str, str | None]:
        """A light asks to pair. Returns ('pending', None), ('approved', token) or ('taken', None)."""
        now_s = fmt_utc(self.now())
        with self._tx() as db:
            row = db.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
            if row is None:
                db.execute(
                    "INSERT INTO devices (id, kind, name, status, created_at)"
                    " VALUES (?, 'light', NULL, 'pending', ?)",
                    (device_id, now_s),
                )
                log.info("light %s asked to pair", device_id)
                return "pending", None
            if row["status"] == "pending":
                return "pending", None
            if row["token_delivered"]:
                return "taken", None
            # Approved and not yet delivered: issue the token now, store only its hash.
            token = secrets.token_hex(32)
            db.execute(
                "UPDATE devices SET token_hash = ?, token_delivered = 1 WHERE id = ?",
                (hash_token(token), device_id),
            )
            log.info("light %s received its token", device_id)
            return "approved", token

    def approve(self, device_id: str, name: str) -> dict | str:
        """Returns the device, or 'missing' / 'not_pending'."""
        with self._tx() as db:
            row = db.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
            if row is None:
                return "missing"
            if row["status"] != "pending":
                return "not_pending"
            db.execute("UPDATE devices SET status = 'approved', name = ? WHERE id = ?",
                       (name, device_id))
            row = db.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        log.info("light %s approved as %r", device_id, name)
        return self._device_dict(row)

    def delete_device(self, device_id: str) -> bool:
        with self._tx() as db:
            cur = db.execute("DELETE FROM devices WHERE id = ?", (device_id,))
        return cur.rowcount > 0

    # ---- push subscriptions -------------------------------------------

    def set_push(self, device_id: str, endpoint: str, p256dh: str, auth: str) -> str:
        """Store an app's subscription. Returns 'ok', 'missing' or 'not_app'."""
        with self._tx() as db:
            row = db.execute("SELECT kind FROM devices WHERE id = ?", (device_id,)).fetchone()
            if row is None:
                return "missing"
            if row["kind"] != "app":
                return "not_app"
            db.execute(
                "UPDATE devices SET push_endpoint = ?, push_p256dh = ?, push_auth = ? WHERE id = ?",
                (endpoint, p256dh, auth, device_id),
            )
        log.info("device %s subscribed to push", device_id)
        return "ok"

    def clear_push(self, device_id: str, endpoint: str | None = None) -> bool:
        """Remove a subscription (only if it is still `endpoint`, when given).

        Returns False if the device does not exist.
        """
        with self._tx() as db:
            if db.execute("SELECT 1 FROM devices WHERE id = ?", (device_id,)).fetchone() is None:
                return False
            sql = ("UPDATE devices SET push_endpoint = NULL, push_p256dh = NULL, push_auth = NULL"
                   " WHERE id = ?")
            args: list = [device_id]
            if endpoint is not None:
                sql += " AND push_endpoint = ?"
                args.append(endpoint)
            db.execute(sql, args)
        return True

    def push_subscriptions(self) -> list[tuple[str, str]]:
        """(device id, endpoint) for every approved device with a subscription."""
        with self._lock:
            rows = self._db.execute(
                "SELECT id, push_endpoint FROM devices"
                " WHERE push_endpoint IS NOT NULL AND status = 'approved' ORDER BY id"
            ).fetchall()
        return [(r["id"], r["push_endpoint"]) for r in rows]

    def create_app(self, name: str) -> tuple[str, str]:
        now_s = fmt_utc(self.now())
        token = secrets.token_hex(32)
        with self._tx() as db:
            while True:
                app_id = "app-" + secrets.token_hex(4)
                if db.execute("SELECT 1 FROM devices WHERE id = ?", (app_id,)).fetchone() is None:
                    break
            db.execute(
                "INSERT INTO devices (id, kind, name, status, token_hash, token_delivered, created_at)"
                " VALUES (?, 'app', ?, 'approved', ?, 1, ?)",
                (app_id, name, hash_token(token), now_s),
            )
        log.info("app %s logged in as %r", app_id, name)
        return app_id, token


# ---- Web Push (docs/api-v2.md, "Push notifications") ----------------------


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


P256_OID = bytes.fromhex("06082a8648ce3d030107")  # prime256v1


def der_signature_to_raw(der: bytes) -> bytes:
    """ECDSA signature from openssl (DER SEQUENCE of r, s) to JWS form (r || s, 64 bytes)."""
    if len(der) < 8 or der[0] != 0x30 or der[1] != len(der) - 2:
        raise ValueError("not a DER ECDSA signature")
    out, i = b"", 2
    for _ in range(2):
        if der[i] != 0x02:
            raise ValueError("not a DER ECDSA signature")
        n = der[i + 1]
        out += int.from_bytes(der[i + 2:i + 2 + n], "big").to_bytes(32, "big")
        i += 2 + n
    return out


class Vapid:
    """Signs VAPID headers (RFC 8292) with the openssl command; no crypto in Python.

    One ES256 JWT per push service origin, reused until it is within an hour of expiry.
    """

    def __init__(self, private_key_pem: str, subject: str, openssl: str = "openssl"):
        if not subject.startswith(("https://", "mailto:")):
            raise ValueError("VAPID_SUBJECT must start with https:// or mailto:")
        self.subject = subject
        self._openssl = openssl
        # openssl reads the key from a file only readable by this user.
        self._dir = tempfile.TemporaryDirectory(prefix="vapid-")
        self.key_path = os.path.join(self._dir.name, "key.pem")
        fd = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(private_key_pem.strip() + "\n")
        try:
            der = self._run(["pkey", "-in", self.key_path, "-pubout", "-outform", "DER"])
            if P256_OID not in der or der[-65] != 0x04:
                raise ValueError("VAPID_PRIVATE_KEY must be a P-256 (prime256v1) key")
        except (OSError, subprocess.SubprocessError) as e:
            self.close()
            raise ValueError(f"VAPID_PRIVATE_KEY unusable (is openssl installed?): {e}")
        except ValueError:
            self.close()
            raise
        self.public_key = b64url(der[-65:])
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[str, int]] = {}

    def close(self) -> None:
        self._dir.cleanup()

    def _run(self, args: list[str], data: bytes | None = None) -> bytes:
        return subprocess.run([self._openssl, *args], input=data, capture_output=True,
                              check=True, timeout=10).stdout

    def header(self, endpoint: str, now: float | None = None) -> str:
        parts = urlsplit(endpoint)
        aud = f"{parts.scheme}://{parts.netloc}"
        now = int(time.time() if now is None else now)
        with self._lock:
            cached = self._cache.get(aud)
            if cached is None or cached[1] - now < 3600:
                head = b64url(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
                claims = {"aud": aud, "exp": now + VAPID_JWT_SECONDS, "sub": self.subject}
                body = b64url(json.dumps(claims, separators=(",", ":")).encode())
                signing_input = f"{head}.{body}"
                der = self._run(["dgst", "-sha256", "-sign", self.key_path], signing_input.encode())
                cached = (f"{signing_input}.{b64url(der_signature_to_raw(der))}", claims["exp"])
                self._cache[aud] = cached
        return f"vapid t={cached[0]}, k={self.public_key}"


class PushSender(threading.Thread):
    """Sends one empty push to every subscription whenever notify() is called.

    Runs in the background so no request waits for a push service. Calls that arrive
    while a round is running are folded into one more round.
    """

    def __init__(self, store: Store, vapid: Vapid,
                 retry_seconds: float = PUSH_RETRY_SECONDS,
                 timeout: float = PUSH_TIMEOUT_SECONDS):
        super().__init__(daemon=True, name="push")
        self.store = store
        self.vapid = vapid
        self.retry_seconds = retry_seconds
        self.timeout = timeout
        self._wake = threading.Event()
        self._stopped = threading.Event()
        self.rounds = 0  # finished rounds, for tests

    def notify(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stopped.set()
        self._wake.set()
        self.join()

    def run(self) -> None:
        while True:
            self._wake.wait()
            if self._stopped.is_set():
                return
            self._wake.clear()
            try:
                self.send_round()
            except Exception:
                log.exception("push round failed")
            self.rounds += 1

    def send_round(self) -> None:
        retry = []
        for device_id, endpoint in self.store.push_subscriptions():
            if self._send(device_id, endpoint) == "retry":
                retry.append((device_id, endpoint))
        # One more try a minute later, unless a newer change starts a new round first.
        if retry and not self._wake.wait(self.retry_seconds) and not self._stopped.is_set():
            for device_id, endpoint in retry:
                self._send(device_id, endpoint)

    def _send(self, device_id: str, endpoint: str) -> str:
        try:
            request = urllib.request.Request(endpoint, data=b"", method="POST", headers={
                "TTL": str(PUSH_TTL_SECONDS),
                "Urgency": "high",
                "Topic": "status",
                "Authorization": self.vapid.header(endpoint),
            })
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status = response.status
        except urllib.error.HTTPError as e:
            status = e.code
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            log.warning("push to %s failed: %s", device_id, e)
            return "retry"
        if 200 <= status < 300:
            return "ok"
        if status in (404, 410):
            log.info("push subscription of %s is gone (%d); removed", device_id, status)
            self.store.clear_push(device_id, endpoint)
            return "gone"
        log.warning("push to %s answered %d", device_id, status)
        return "retry" if status == 429 or status >= 500 else "failed"


# ---- validation -----------------------------------------------------------


def _check_fields(data: dict, allowed: set[str]) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ApiError(HTTPStatus.BAD_REQUEST, f"unknown field: {unknown[0]}")


def _check_str(data: dict, key: str, min_len: int, max_len: int) -> str:
    value = data[key]
    if not isinstance(value, str) or not min_len <= len(value) <= max_len:
        raise ApiError(HTTPStatus.BAD_REQUEST, f"{key} must be a string of {min_len}-{max_len} characters")
    return value


def _check_reminder_fields(data: dict) -> dict:
    """Validate the writable reminder fields present in data; return them."""
    out: dict = {}
    if "name" in data:
        out["name"] = _check_str(data, "name", 1, 100)
    if "description" in data:
        out["description"] = _check_str(data, "description", 0, 1000)
    if "enabled" in data:
        if not isinstance(data["enabled"], bool):
            raise ApiError(HTTPStatus.BAD_REQUEST, "enabled must be true or false")
        out["enabled"] = data["enabled"]
    for key in ("begin_time", "end_time"):
        if key in data:
            if not isinstance(data[key], str) or not TIME_RE.match(data[key]):
                raise ApiError(HTTPStatus.BAD_REQUEST, f"{key} must be HH:MM (24-hour)")
            out[key] = data[key]
    if "timezone" in data:
        tz = data["timezone"]
        try:
            if not isinstance(tz, str) or not tz:
                raise ValueError
            ZoneInfo(tz)
        except (ValueError, ZoneInfoNotFoundError):
            raise ApiError(HTTPStatus.BAD_REQUEST, "timezone must be an IANA time zone name")
        out["timezone"] = tz
    return out


REMINDER_FIELDS = {"name", "description", "enabled", "begin_time", "end_time", "timezone"}


# ---- HTTP -----------------------------------------------------------------


class Caller:
    """Who made a request: kind is admin, enrollment, light or app."""

    def __init__(self, kind: str, device_id: str | None = None):
        self.kind = kind
        self.device_id = device_id


class Handler(BaseHTTPRequestHandler):
    server_version = "ReminderLight/2.0"
    protocol_version = "HTTP/1.1"

    ROUTES = [
        (re.compile(r"^/api/status$"), {"GET": "status"}),
        (re.compile(r"^/api/confirmations$"), {"POST": "confirm"}),
        (re.compile(r"^/api/reminders$"), {"GET": "list_reminders", "POST": "create_reminder"}),
        (re.compile(r"^/api/reminders/([^/]+)$"),
         {"GET": "get_reminder", "PATCH": "update_reminder", "DELETE": "delete_reminder"}),
        (re.compile(r"^/api/events$"), {"GET": "list_events"}),
        (re.compile(r"^/api/devices$"), {"GET": "list_devices"}),
        (re.compile(r"^/api/devices/claims$"), {"POST": "claim"}),
        (re.compile(r"^/api/devices/([^/]+)/approve$"), {"POST": "approve"}),
        (re.compile(r"^/api/devices/([^/]+)/push$"), {"PUT": "put_push", "DELETE": "delete_push"}),
        (re.compile(r"^/api/push/key$"), {"GET": "push_key"}),
        (re.compile(r"^/api/devices/([^/]+)$"), {"DELETE": "delete_device"}),
        (re.compile(r"^/api/sessions$"), {"POST": "login"}),
    ]

    @property
    def store(self) -> Store:
        return self.server.store  # type: ignore[attr-defined]

    # ---- plumbing -------------------------------------------------------

    def log_message(self, fmt, *args):  # route http.server logs through logging
        log.info("%s %s", self.address_string(), fmt % args)

    def _send(self, status: HTTPStatus, payload=None) -> None:
        body = b"" if payload is None else json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        if payload is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _caller(self) -> Caller:
        """Identify the token, or raise 401."""
        header = self.headers.get("Authorization", "")
        scheme, _, token = header.partition(" ")
        token = token.strip()
        if scheme.lower() == "bearer" and token:
            raw = token.encode()
            # Compare against both config tokens every time (constant-time, no early exit).
            is_admin = hmac.compare_digest(raw, self.server.admin_token)  # type: ignore[attr-defined]
            is_enroll = hmac.compare_digest(raw, self.server.enrollment_token)  # type: ignore[attr-defined]
            if is_admin:
                return Caller("admin")
            if is_enroll:
                return Caller("enrollment")
            device = self.store.device_for_token(token)
            if device is not None:
                return Caller(device["kind"], device["id"])
        raise ApiError(HTTPStatus.UNAUTHORIZED, "missing or invalid token")

    def _authorize(self, op: str) -> Caller:
        caller = self._caller()
        if op == "claim":
            ok = caller.kind == "enrollment"
        elif caller.kind in ("admin", "app"):
            ok = True
        elif caller.kind == "light":
            ok = op in LIGHT_ALLOWED
        else:
            ok = False
        if not ok:
            raise ApiError(HTTPStatus.FORBIDDEN, "this token may not do that")
        return caller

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
        path = path.rstrip("/") or "/"
        try:
            for pattern, methods in self.ROUTES:
                m = pattern.match(path)
                if m is None:
                    continue
                op = methods.get(method)
                if op is None:
                    raise ApiError(HTTPStatus.METHOD_NOT_ALLOWED, "method not allowed")
                getattr(self, "_op_" + op)(query, *m.groups())
                return
            raise ApiError(HTTPStatus.NOT_FOUND, "not found")
        except ApiError as e:
            # The body may be unread; close so leftovers cannot corrupt a kept-alive
            # connection's next request.
            self.close_connection = True
            self._send(e.status, {"error": e.message})
        except Exception:
            log.exception("%s %s failed", method, self.path)
            self.close_connection = True
            self._send(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "internal error"})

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

    # ---- status and confirmations ---------------------------------------

    def _op_status(self, _query: str) -> None:
        self._authorize("status")
        try:
            status = self.store.status()
        except sqlite3.Error:
            log.exception("status failed")
            status = "error"
        self._send(HTTPStatus.OK, {"status": status})

    def _op_confirm(self, _query: str) -> None:
        caller = self._authorize("confirm")
        data = self._read_json()
        _check_fields(data, {"device_id"})
        device_id = data.get("device_id")
        if not isinstance(device_id, str) or not DEVICE_ID_RE.match(device_id):
            raise ApiError(HTTPStatus.BAD_REQUEST,
                           "device_id must be 1-64 characters: letters, digits, '-' or '_'")
        if caller.kind != "admin" and device_id != caller.device_id:
            raise ApiError(HTTPStatus.FORBIDDEN, "device_id must be your own")
        self._send(HTTPStatus.OK, {"confirmed": self.store.confirm_all(device_id)})

    # ---- reminders ------------------------------------------------------

    @staticmethod
    def _check_reminder_id(reminder_id: str) -> None:
        if not REMINDER_ID_RE.match(reminder_id):
            raise ApiError(HTTPStatus.NOT_FOUND, "no such reminder")

    def _op_list_reminders(self, _query: str) -> None:
        self._authorize("list_reminders")
        self._send(HTTPStatus.OK, {"reminders": self.store.list_reminders()})

    def _op_create_reminder(self, _query: str) -> None:
        self._authorize("create_reminder")
        data = self._read_json()
        _check_fields(data, REMINDER_FIELDS)
        for key in ("name", "begin_time", "end_time"):
            if key not in data:
                raise ApiError(HTTPStatus.BAD_REQUEST, f"{key} is required")
        fields = {"description": "", "enabled": True, "timezone": DEFAULT_TIMEZONE}
        fields.update(_check_reminder_fields(data))
        if fields["begin_time"] == fields["end_time"]:
            raise ApiError(HTTPStatus.BAD_REQUEST, "begin_time must differ from end_time")
        reminder = self.store.create_reminder(fields)
        log.info("reminder %s created", reminder["id"])
        self._send(HTTPStatus.CREATED, reminder)

    def _op_get_reminder(self, _query: str, reminder_id: str) -> None:
        self._authorize("get_reminder")
        self._check_reminder_id(reminder_id)
        reminder = self.store.get_reminder(reminder_id)
        if reminder is None:
            raise ApiError(HTTPStatus.NOT_FOUND, "no such reminder")
        self._send(HTTPStatus.OK, reminder)

    def _op_update_reminder(self, _query: str, reminder_id: str) -> None:
        self._authorize("update_reminder")
        self._check_reminder_id(reminder_id)
        data = self._read_json()
        _check_fields(data, REMINDER_FIELDS)
        if not data:
            raise ApiError(HTTPStatus.BAD_REQUEST, "send at least one field")
        reminder = self.store.update_reminder(reminder_id, _check_reminder_fields(data))
        if reminder is None:
            raise ApiError(HTTPStatus.NOT_FOUND, "no such reminder")
        log.info("reminder %s updated", reminder_id)
        self._send(HTTPStatus.OK, reminder)

    def _op_delete_reminder(self, _query: str, reminder_id: str) -> None:
        self._authorize("delete_reminder")
        self._check_reminder_id(reminder_id)
        if not self.store.delete_reminder(reminder_id):
            raise ApiError(HTTPStatus.NOT_FOUND, "no such reminder")
        log.info("reminder %s deleted", reminder_id)
        self._send(HTTPStatus.NO_CONTENT)

    # ---- events ---------------------------------------------------------

    def _op_list_events(self, query: str) -> None:
        self._authorize("list_events")
        try:
            params = parse_qs(query, keep_blank_values=True, strict_parsing=bool(query))
        except ValueError:
            raise ApiError(HTTPStatus.BAD_REQUEST, "malformed query")
        allowed = {"reminder_id", "type", "device_id", "since", "until", "limit", "before_id"}
        filters: dict = {}
        limit = 50
        for key, values in params.items():
            if key not in allowed:
                raise ApiError(HTTPStatus.BAD_REQUEST, f"unknown parameter: {key}")
            if len(values) != 1:
                raise ApiError(HTTPStatus.BAD_REQUEST, f"{key} given more than once")
            value = values[0]
            if key == "reminder_id" and not REMINDER_ID_RE.match(value):
                raise ApiError(HTTPStatus.BAD_REQUEST, "reminder_id is not a reminder id")
            if key == "type" and value not in EVENT_TYPES:
                raise ApiError(HTTPStatus.BAD_REQUEST, "type must be activation, confirmation or missed")
            if key == "device_id" and not DEVICE_ID_RE.match(value):
                raise ApiError(HTTPStatus.BAD_REQUEST, "device_id is not a device id")
            if key in ("since", "until"):
                try:
                    value = fmt_utc(parse_utc(value))
                except ValueError:
                    raise ApiError(HTTPStatus.BAD_REQUEST, f"{key} must be an ISO 8601 time with offset, e.g. 2026-12-08T12:00:00Z")
            if key == "before_id":
                if not value.isdigit() or int(value) < 1:
                    raise ApiError(HTTPStatus.BAD_REQUEST, "before_id must be an event id")
                filters[key] = int(value)
                continue
            if key == "limit":
                try:
                    limit = int(value)
                except ValueError:
                    raise ApiError(HTTPStatus.BAD_REQUEST, "limit must be an integer")
                if not 1 <= limit <= MAX_EVENTS_LIMIT:
                    raise ApiError(HTTPStatus.BAD_REQUEST, f"limit must be 1-{MAX_EVENTS_LIMIT}")
                continue
            filters[key] = value
        self._send(HTTPStatus.OK, {"events": self.store.list_events(filters, limit)})

    # ---- devices --------------------------------------------------------

    def _op_list_devices(self, _query: str) -> None:
        self._authorize("list_devices")
        self._send(HTTPStatus.OK, {"devices": self.store.list_devices()})

    def _op_claim(self, _query: str) -> None:
        self._authorize("claim")
        data = self._read_json()
        _check_fields(data, {"device_id"})
        device_id = data.get("device_id")
        if not isinstance(device_id, str) or not LIGHT_ID_RE.match(device_id):
            raise ApiError(HTTPStatus.BAD_REQUEST, "device_id must be rl- and 12 lowercase hex digits")
        result, token = self.store.claim(device_id)
        if result == "pending":
            self._send(HTTPStatus.ACCEPTED, {"status": "pending"})
        elif result == "approved":
            self._send(HTTPStatus.OK, {"status": "approved", "token": token})
        else:
            raise ApiError(HTTPStatus.CONFLICT, "already paired; delete the device to pair it again")

    def _op_approve(self, _query: str, device_id: str) -> None:
        self._authorize("approve")
        data = self._read_json()
        _check_fields(data, {"name"})
        if "name" not in data:
            raise ApiError(HTTPStatus.BAD_REQUEST, "name is required")
        name = _check_str(data, "name", 1, 100)
        result = self.store.approve(device_id, name)
        if result == "missing":
            raise ApiError(HTTPStatus.NOT_FOUND, "no such device")
        if result == "not_pending":
            raise ApiError(HTTPStatus.CONFLICT, "device is not pending")
        self._send(HTTPStatus.OK, result)

    def _op_delete_device(self, _query: str, device_id: str) -> None:
        self._authorize("delete_device")
        if not self.store.delete_device(device_id):
            raise ApiError(HTTPStatus.NOT_FOUND, "no such device")
        log.info("device %s deleted", device_id)
        self._send(HTTPStatus.NO_CONTENT)

    # ---- push -----------------------------------------------------------

    def _op_push_key(self, _query: str) -> None:
        self._authorize("push_key")
        vapid: Vapid | None = self.server.vapid  # type: ignore[attr-defined]
        if vapid is None:
            raise ApiError(HTTPStatus.SERVICE_UNAVAILABLE, "push notifications are not configured")
        self._send(HTTPStatus.OK, {"public_key": vapid.public_key})

    def _own_device(self, op: str, device_id: str) -> None:
        caller = self._authorize(op)
        if caller.kind != "admin" and device_id != caller.device_id:
            raise ApiError(HTTPStatus.FORBIDDEN, "only your own device")

    def _op_put_push(self, _query: str, device_id: str) -> None:
        self._own_device("put_push", device_id)
        data = self._read_json()
        _check_fields(data, {"endpoint", "keys", "expirationTime"})
        endpoint = data.get("endpoint")
        if (not isinstance(endpoint, str) or len(endpoint) > 1000
                or not endpoint.startswith("https://") or not urlsplit(endpoint).hostname):
            raise ApiError(HTTPStatus.BAD_REQUEST, "endpoint must be an https URL of up to 1000 characters")
        keys = data.get("keys")
        if not isinstance(keys, dict) or set(keys) - {"p256dh", "auth"}:
            raise ApiError(HTTPStatus.BAD_REQUEST, "keys must hold p256dh and auth")
        for name in ("p256dh", "auth"):
            value = keys.get(name)
            if not isinstance(value, str) or len(value) > 200 or not PUSH_KEY_RE.match(value):
                raise ApiError(HTTPStatus.BAD_REQUEST, f"keys.{name} must be base64url")
        result = self.store.set_push(device_id, endpoint, keys["p256dh"], keys["auth"])
        if result == "missing":
            raise ApiError(HTTPStatus.NOT_FOUND, "no such device")
        if result == "not_app":
            raise ApiError(HTTPStatus.BAD_REQUEST, "only app devices can receive push")
        self._send(HTTPStatus.NO_CONTENT)

    def _op_delete_push(self, _query: str, device_id: str) -> None:
        self._own_device("delete_push", device_id)
        if not self.store.clear_push(device_id):
            raise ApiError(HTTPStatus.NOT_FOUND, "no such device")
        self._send(HTTPStatus.NO_CONTENT)

    # ---- sessions -------------------------------------------------------

    def _op_login(self, _query: str) -> None:
        data = self._read_json()
        _check_fields(data, {"password", "name"})
        for key in ("password", "name"):
            if key not in data:
                raise ApiError(HTTPStatus.BAD_REQUEST, f"{key} is required")
        password = _check_str(data, "password", 1, 200)
        name = _check_str(data, "name", 1, 100)
        limiter: LoginLimiter = self.server.login_limiter  # type: ignore[attr-defined]
        if limiter.blocked():
            raise ApiError(HTTPStatus.TOO_MANY_REQUESTS, "too many failed logins; try again later")
        if not hmac.compare_digest(password.encode(), self.server.app_password):  # type: ignore[attr-defined]
            limiter.failed()
            log.warning("failed login from %s", self.address_string())
            raise ApiError(HTTPStatus.UNAUTHORIZED, "wrong password")
        limiter.reset()
        app_id, token = self.store.create_app(name)
        self._send(HTTPStatus.CREATED, {"device_id": app_id, "token": token})


class LoginLimiter:
    """Blocks logins after LOGIN_MAX_FAILURES wrong passwords within LOGIN_WINDOW_SECONDS.

    One counter for the whole server: there is one user, and behind the proxy every
    client has the same address.
    """

    def __init__(self, monotonic: Callable[[], float] = time.monotonic):
        self._lock = threading.Lock()
        self._failures: list[float] = []
        self._monotonic = monotonic

    def _prune(self) -> None:
        cutoff = self._monotonic() - LOGIN_WINDOW_SECONDS
        self._failures = [t for t in self._failures if t > cutoff]

    def blocked(self) -> bool:
        with self._lock:
            self._prune()
            return len(self._failures) >= LOGIN_MAX_FAILURES

    def failed(self) -> None:
        with self._lock:
            self._failures.append(self._monotonic())

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


class Scheduler(threading.Thread):
    """Runs Store.tick() every TICK_SECONDS so windows open and close without requests."""

    def __init__(self, store: Store, interval: float = TICK_SECONDS):
        super().__init__(daemon=True, name="scheduler")
        self.store = store
        self.interval = interval
        self.stopped = threading.Event()

    def run(self) -> None:
        while not self.stopped.wait(self.interval):
            try:
                self.store.tick()
            except Exception:
                log.exception("scheduler tick failed")

    def stop(self) -> None:
        self.stopped.set()
        self.join()


def make_server(host: str, port: int, admin_token: str, enrollment_token: str,
                app_password: str, db_path: str,
                clock: Callable[[], datetime] = system_clock,
                monotonic: Callable[[], float] = time.monotonic,
                vapid: Vapid | None = None):
    """Build the server. With `vapid`, start httpd.push_sender (a PushSender) yourself."""
    if not admin_token or not enrollment_token or not app_password:
        raise ValueError("ADMIN_TOKEN, ENROLLMENT_TOKEN and APP_PASSWORD must all be set")
    if admin_token == enrollment_token:
        raise ValueError("ADMIN_TOKEN and ENROLLMENT_TOKEN must differ")
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    httpd.store = Store(db_path, clock)  # type: ignore[attr-defined]
    httpd.admin_token = admin_token.encode()  # type: ignore[attr-defined]
    httpd.enrollment_token = enrollment_token.encode()  # type: ignore[attr-defined]
    httpd.app_password = app_password.encode()  # type: ignore[attr-defined]
    httpd.login_limiter = LoginLimiter(monotonic)  # type: ignore[attr-defined]
    httpd.vapid = vapid  # type: ignore[attr-defined]
    httpd.push_sender = None  # type: ignore[attr-defined]
    if vapid is not None:
        sender = PushSender(httpd.store, vapid)  # type: ignore[attr-defined]
        httpd.store.on_firing_change = sender.notify  # type: ignore[attr-defined]
        httpd.push_sender = sender  # type: ignore[attr-defined]
    return httpd


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    db_path = os.environ.get("DB_PATH", str(Path(__file__).with_name("reminder_light.db")))
    try:
        ZoneInfo(DEFAULT_TIMEZONE)
    except ZoneInfoNotFoundError:
        log.error("time zone database not found; install tzdata")
        return 2
    try:
        vapid = None
        if os.environ.get("VAPID_PRIVATE_KEY"):
            vapid = Vapid(os.environ["VAPID_PRIVATE_KEY"], os.environ.get("VAPID_SUBJECT", ""))
            log.info("push notifications on (VAPID public key %s)", vapid.public_key)
        else:
            log.info("push notifications off (no VAPID_PRIVATE_KEY)")
        httpd = make_server(
            host, port,
            os.environ.get("ADMIN_TOKEN", ""),
            os.environ.get("ENROLLMENT_TOKEN", ""),
            os.environ.get("APP_PASSWORD", ""),
            db_path,
            vapid=vapid,
        )
    except ValueError as e:
        log.error("%s", e)
        return 2
    scheduler = Scheduler(httpd.store)  # type: ignore[attr-defined]
    scheduler.start()
    if httpd.push_sender is not None:  # type: ignore[attr-defined]
        httpd.push_sender.start()  # type: ignore[attr-defined]
    log.info("listening on http://%s:%d (db: %s)", host, port, db_path)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        scheduler.stop()
        if httpd.push_sender is not None:  # type: ignore[attr-defined]
            httpd.push_sender.stop()  # type: ignore[attr-defined]
        httpd.store.close()  # type: ignore[attr-defined]
        if vapid is not None:
            vapid.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
