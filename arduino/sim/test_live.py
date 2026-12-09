"""Live test: the real sketch, compiled for the PC, against a deployed server.

Skipped unless SIM_LIVE_SERVER is set to the server's bare origin (no /api, no trailing
slash). It reuses the simulated board from test_integration.py, but the server is the
real one, running on real time, so it cannot move the server's clock or inject faults.
It checks what only a deployed server can show: that the sketch's own requests pair,
poll, confirm and re-pair through the proxy and HTTPS.

    SIM_LIVE_SERVER=https://light.example.com python -m unittest discover -s arduino/sim -v

The fake HTTPClient has no TLS, so the test starts a plain-HTTP forwarder on 127.0.0.1 for
the simulated board; the forwarder makes the real request (HTTPS with the certificate
verified) to the server. Stopping the forwarder stands in for the server going down.

Secrets come from ADMIN_TOKEN and ENROLLMENT_TOKEN, or from AWS SSM if unset (region
AWS_REGION, default us-east-1). Side effects and the rest: docs/testing.md,
"Against a deployed server".
"""

import http.client
import http.server
import json
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone

from test_integration import CLAIM_MS, POLL_MS, RETRY_MS, Device, build_firmware

LIVE = os.environ.get("SIM_LIVE_SERVER", "").strip().rstrip("/")
MAC = "00000000000a"          # not a real ESP32 MAC; smoke_test.sh uses rl-000000000000
LIGHT_ID = "rl-" + MAC
ADMIN = ""
ENROLL = ""


def _ssm(name: str) -> str:
    aws = shutil.which("aws")
    if not aws:
        raise unittest.SkipTest(f"live: set the tokens or install the AWS CLI (for {name})")
    region = os.environ.get("AWS_REGION", "us-east-1")
    result = subprocess.run(
        [aws, "ssm", "get-parameter", "--region", region, "--name", name,
         "--with-decryption", "--query", "Parameter.Value", "--output", "text"],
        capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"cannot read {name} from SSM: {result.stderr.strip()}")
    return result.stdout.strip()


def _send(method: str, path: str, headers: dict, body: bytes | None):
    """One request to the live server. Returns (status, content type, body bytes)."""
    u = urllib.parse.urlsplit(LIVE)
    if u.scheme == "https":
        conn = http.client.HTTPSConnection(u.hostname, u.port, timeout=15,
                                           context=ssl.create_default_context())
    else:
        conn = http.client.HTTPConnection(u.hostname, u.port, timeout=15)
    try:
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.getheader("Content-Type", ""), resp.read()
    finally:
        conn.close()


def admin(method: str, path: str, body=None):
    """Admin call straight to the live server. Returns (status, parsed JSON or None)."""
    headers = {"Authorization": f"Bearer {ADMIN}"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    status, _, raw = _send(method, path, headers, data)
    return status, (json.loads(raw) if raw else None)


def delete_test_light():
    status, reply = admin("DELETE", f"/api/devices/{LIGHT_ID}")
    if status not in (204, 404):
        raise RuntimeError(f"cannot delete {LIGHT_ID}: {status} {reply}")


def setUpModule():
    global ADMIN, ENROLL
    if not LIVE:
        raise unittest.SkipTest("set SIM_LIVE_SERVER to run against a deployed server")
    build_firmware()
    ADMIN = os.environ.get("ADMIN_TOKEN") or _ssm("/reminder-light/admin-token")
    ENROLL = os.environ.get("ENROLLMENT_TOKEN") or _ssm("/reminder-light/enrollment-token")
    status, reply = admin("GET", "/api/status")
    if status != 200:
        raise RuntimeError(f"live server: GET /api/status with the admin token -> {status} {reply}")
    # A press confirms every firing reminder, so never run while a real one is active.
    if reply != {"status": "waiting"} and os.environ.get("SIM_LIVE_FORCE") != "1":
        raise RuntimeError(f"live status is {reply}; refusing to run (SIM_LIVE_FORCE=1 overrides)")
    delete_test_light()          # left over from an interrupted run


def tearDownModule():
    if LIVE and ADMIN:
        delete_test_light()


class Forwarder(http.server.ThreadingHTTPServer):
    """Plain HTTP on 127.0.0.1 for the simulated board, the real request onwards."""

    daemon_threads = True

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _forward(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else None
            headers = {k: self.headers[k] for k in ("Authorization", "Content-Type")
                       if self.headers[k]}
            try:
                status, ctype, data = _send(self.command, self.path, headers, body)
            except OSError as e:
                status, ctype = 502, "application/json"
                data = json.dumps({"error": f"forwarder: {e}"}).encode()
            self.send_response(status)
            if ctype:
                self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
            self.close_connection = True

        do_GET = do_PUT = do_POST = do_DELETE = _forward

        def log_message(self, *args):
            pass

    def __init__(self, port: int):
        super().__init__(("127.0.0.1", port), self.Handler)


class LiveServerTest(unittest.TestCase):
    """Each test starts with a fresh, unpaired test light and removes it at the end."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.nvs = os.path.join(self.tmp.name, "nvs.txt")
        self.port = 0
        self.fwd = None
        self.reminders = []
        self.devices = []
        self._start_forwarder()

    def tearDown(self):
        for d in self.devices:
            d.close()
        if self.fwd:
            self._stop_forwarder()
        for rid in self.reminders:
            admin("DELETE", f"/api/reminders/{rid}")
        delete_test_light()
        self.tmp.cleanup()

    # ---- helpers ----

    def _start_forwarder(self):
        self.fwd = Forwarder(self.port)
        self.port = self.fwd.server_address[1]   # same port again after a restart
        self.thread = threading.Thread(target=self.fwd.serve_forever, daemon=True)
        self.thread.start()

    def _stop_forwarder(self):
        self.fwd.shutdown()
        self.fwd.server_close()
        self.thread.join()
        self.fwd = None

    def admin(self, method, path, body=None, expect=None):
        status, reply = admin(method, path, body)
        if expect is not None:
            self.assertEqual(status, expect, reply)
        else:
            self.assertLess(status, 300, reply)
        return reply

    def boot(self, enrollment=None) -> Device:
        d = Device(f"http://127.0.0.1:{self.port}", self.nvs, enrollment or ENROLL, MAC)
        self.devices.append(d)
        return d

    def light_on_server(self):
        lights = {d["id"]: d for d in self.admin("GET", "/api/devices")["devices"]}
        return lights.get(LIGHT_ID)

    def pair(self, dev: Device):
        dev.run(100)                             # first claim: pending
        self.assertEqual(self.light_on_server()["status"], "pending", dev.log())
        self.admin("POST", f"/api/devices/{LIGHT_ID}/approve", {"name": "sim live test"})
        dev.run(CLAIM_MS + 100)                  # next claim: token, then a poll
        self.assertIn("Paired: token stored", dev.log())
        self.assertEqual(self.light_on_server()["status"], "approved")

    def add_reminder_next_minute(self) -> tuple[str, datetime]:
        """A 2-minute UTC reminder starting at the next minute at least 20 s away."""
        now = datetime.now(timezone.utc)
        begin = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
        if (begin - now).total_seconds() < 20:
            begin += timedelta(minutes=1)
        end = begin + timedelta(minutes=2)
        rem = self.admin("POST", "/api/reminders", {
            "name": f"sim-live-{int(now.timestamp())}", "timezone": "UTC",
            "begin_time": begin.strftime("%H:%M"), "end_time": end.strftime("%H:%M")},
            expect=201)
        self.reminders.append(rem["id"])
        return rem["id"], begin

    # ---- tests ----

    def test_pairs_and_shows_waiting(self):
        dev = self.boot()
        self.assertIn("No token: pairing", dev.log())
        self.assertEqual(dev.pattern(3_000), "pairing")
        self.pair(dev)
        dev.run(POLL_MS + 100)
        self.assertGreaterEqual(dev.count("GET /api/status -> 200"), 2, dev.log())
        self.assertEqual(dev.pattern(), "waiting", dev.log())

    def test_reminder_fires_and_offline_press_is_delivered(self):
        dev = self.boot()
        self.pair(dev)
        rid, begin = self.add_reminder_next_minute()
        time.sleep(max(0.0, (begin - datetime.now(timezone.utc)).total_seconds()) + 2)
        dev.run(POLL_MS + 100)
        self.assertEqual(dev.pattern(), "firing", dev.log())

        self._stop_forwarder()                   # server unreachable from the board
        dev.press()
        dev.run(2 * RETRY_MS + 100)
        self.assertEqual(dev.pattern(), "error")
        self.assertGreaterEqual(dev.count("Confirmation POST -> HTTP -1"), 2, dev.log())

        self._start_forwarder()
        dev.run(RETRY_MS + 100)
        self.assertEqual(dev.count("Confirmation POST -> HTTP 200"), 1, dev.log())
        self.assertIn("Confirmed: 1", dev.log())
        dev.run(POLL_MS + 100)
        self.assertEqual(dev.pattern(), "confirmed", dev.log())

        events = self.admin("GET", f"/api/events?reminder_id={rid}")["events"]
        conf = [e for e in events if e["type"] == "confirmation"]
        self.assertEqual(len(conf), 1, events)
        self.assertEqual(conf[0]["device_id"], LIGHT_ID)
        self.assertEqual(self.admin("GET", "/api/status"), {"status": "confirmed"})

    def test_deleted_light_pairs_again(self):
        dev = self.boot()
        self.pair(dev)
        claims = dev.count("POST /api/devices/claims -> 202")
        self.admin("DELETE", f"/api/devices/{LIGHT_ID}", expect=204)
        dev.run(POLL_MS + 100)                   # 401: forget the token, claim again
        self.assertIn("Token rejected (401)", dev.log())
        self.assertEqual(dev.count("POST /api/devices/claims -> 202"), claims + 1, dev.log())
        self.assertEqual(self.light_on_server()["status"], "pending")

    def test_wrong_enrollment_token(self):
        dev = self.boot(enrollment="not-the-enrollment-token")
        dev.run(CLAIM_MS + 100)
        self.assertGreaterEqual(dev.count("Claim refused, HTTP 401: check ENROLLMENT_TOKEN"), 2)
        self.assertIsNone(self.light_on_server())


if __name__ == "__main__":
    unittest.main(verbosity=2)
