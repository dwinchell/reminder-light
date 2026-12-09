"""Tests for push notifications and event paging (docs/api-v2.md, "Push notifications").

Run with the other tests: python -m unittest -v
The VAPID tests need the openssl command; they are skipped without it.
"""

import base64
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import reminder_server
from test_reminder_server import ADMIN, LIGHT_ID, ServerTestBase

OPENSSL = shutil.which("openssl")


def make_key(curve="prime256v1") -> str:
    return subprocess.run([OPENSSL, "ecparam", "-name", curve, "-genkey", "-noout"],
                          capture_output=True, check=True, text=True).stdout


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def raw_to_der(raw: bytes) -> bytes:
    """JWS r || s back to a DER ECDSA signature, for openssl -verify."""
    def integer(b: bytes) -> bytes:
        b = b.lstrip(b"\0") or b"\0"
        if b[0] & 0x80:
            b = b"\0" + b
        return bytes([0x02, len(b)]) + b
    body = integer(raw[:32]) + integer(raw[32:])
    return bytes([0x30, len(body)]) + body


class FakePushService:
    """Records POSTs; answers each path with a status from `statuses` (default 201)."""

    def __init__(self):
        self.requests = []
        self.statuses = {}
        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                service.requests.append((self.path, self.headers, body))
                status = service.statuses.get(self.path, 201)
                if isinstance(status, list):
                    status = status.pop(0) if len(status) > 1 else status[0]
                self.send_response(status)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def wait_for(self, count, timeout=5.0):
        deadline = time.monotonic() + timeout
        while len(self.requests) < count and time.monotonic() < deadline:
            time.sleep(0.02)
        return self.requests

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


SUBSCRIPTION = {
    "endpoint": "https://fcm.googleapis.com/fcm/send/abc123",
    "expirationTime": None,
    "keys": {"p256dh": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM",
             "auth": "tBHItJI5svbpez7KI4CCXg"},
}


class PagingTest(ServerTestBase):
    def test_before_id_pages_without_skipping_shared_timestamps(self):
        self.clock.set_local("06:00")
        for name in ("A", "B", "C"):
            self.create("07:00", "09:00", name=name)
        self.clock.set_local("07:00")
        self.status()                      # three activations, all at 12:00:00Z
        self.clock.set_local("07:05")
        self.confirm()                     # three confirmations, all at 12:05:00Z
        everything = [e["id"] for e in self.events()]
        self.assertEqual(len(everything), 6)
        seen, before = [], None
        while True:
            page = self.events(f"?limit=2&before_id={before}" if before else "?limit=2")
            if not page:
                break
            seen += [e["id"] for e in page]
            before = page[-1]["id"]
        self.assertEqual(seen, everything)

    def test_before_id_validation(self):
        for q in ("?before_id=0", "?before_id=x", "?before_id=999"):
            self.assertEqual(self.req("GET", "/api/events" + q, ADMIN)[0], 400, q)


class PushOffTest(ServerTestBase):
    def test_key_is_503_and_subscriptions_still_stored(self):
        app_id, token = self.login()
        self.assertEqual(self.req("GET", "/api/push/key", token)[0], 503)
        self.assertEqual(self.req("PUT", f"/api/devices/{app_id}/push", token, SUBSCRIPTION)[0], 204)


@unittest.skipUnless(OPENSSL, "needs the openssl command")
class VapidTest(unittest.TestCase):
    def setUp(self):
        self.vapid = reminder_server.Vapid(make_key(), "https://light.example.com")
        self.addCleanup(self.vapid.close)

    def test_public_key_is_an_uncompressed_p256_point(self):
        point = b64url_decode(self.vapid.public_key)
        self.assertEqual((len(point), point[0]), (65, 4))

    def test_header_is_a_valid_es256_jwt(self):
        header = self.vapid.header("https://fcm.googleapis.com/fcm/send/abc", now=1_000_000)
        self.assertRegex(header, r"^vapid t=[\w-]+\.[\w-]+\.[\w-]+, k=[\w-]{87}$")
        token = header.split("t=")[1].split(",")[0]
        head, claims, sig = token.split(".")
        self.assertEqual(json.loads(b64url_decode(head)), {"typ": "JWT", "alg": "ES256"})
        self.assertEqual(json.loads(b64url_decode(claims)), {
            "aud": "https://fcm.googleapis.com", "exp": 1_000_000 + 12 * 3600,
            "sub": "https://light.example.com"})
        with tempfile.TemporaryDirectory() as tmp:
            pub = os.path.join(tmp, "pub.pem")
            sigfile = os.path.join(tmp, "sig.der")
            subprocess.run([OPENSSL, "pkey", "-in", self.vapid.key_path, "-pubout", "-out", pub],
                           check=True, capture_output=True)
            with open(sigfile, "wb") as f:
                f.write(raw_to_der(b64url_decode(sig)))
            result = subprocess.run([OPENSSL, "dgst", "-sha256", "-verify", pub, "-signature", sigfile],
                                    input=f"{head}.{claims}".encode(), capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_jwt_is_reused_per_origin_until_near_expiry(self):
        a = self.vapid.header("https://fcm.googleapis.com/x", now=1_000_000)
        self.assertEqual(a, self.vapid.header("https://fcm.googleapis.com/y", now=1_000_000 + 3600))
        self.assertNotEqual(a, self.vapid.header("https://push.example.org/y", now=1_000_000))
        self.assertNotEqual(a, self.vapid.header("https://fcm.googleapis.com/x", now=1_000_000 + 11.5 * 3600))

    def test_rejects_other_curves_and_bad_subjects(self):
        for key, subject in ((make_key("secp384r1"), "https://light.example.com"),
                             (make_key(), "light.example.com"),
                             ("not a key", "https://light.example.com")):
            with self.assertRaises(ValueError):
                reminder_server.Vapid(key, subject)


@unittest.skipUnless(OPENSSL, "needs the openssl command")
class PushTest(ServerTestBase):
    def setUp(self):
        self.vapid = reminder_server.Vapid(make_key(), "https://light.example.com")
        self.addCleanup(self.vapid.close)
        self.push = FakePushService()
        super().setUp()

    def tearDown(self):
        super().tearDown()
        self.push.close()

    def subscribe(self, app_id, path="/sub/1"):
        # Stored directly: the API only accepts https endpoints.
        self.assertEqual(self.httpd.store.set_push(app_id, self.push.url + path, "k", "a"), "ok")

    # ---- API --------------------------------------------------------------

    def test_key_endpoint(self):
        _, token = self.login()
        self.assertEqual(self.req("GET", "/api/push/key", token),
                         (200, {"public_key": self.vapid.public_key}))
        light = self.pair_light()
        self.assertEqual(self.req("GET", "/api/push/key", light)[0], 403)

    def test_store_and_remove_own_subscription(self):
        app_id, token = self.login()
        path = f"/api/devices/{app_id}/push"
        self.assertEqual(self.req("PUT", path, token, SUBSCRIPTION), (204, None))
        device = self.req("GET", "/api/devices", token)[1]["devices"][0]
        self.assertTrue(device["push"])
        self.assertEqual(self.httpd.store.push_subscriptions(), [(app_id, SUBSCRIPTION["endpoint"])])
        self.assertEqual(self.req("DELETE", path, token), (204, None))
        self.assertEqual(self.req("DELETE", path, token), (204, None))   # safe to repeat
        self.assertFalse(self.req("GET", "/api/devices", token)[1]["devices"][0]["push"])

    def test_subscription_rights_and_validation(self):
        app_id, token = self.login("Phone")
        other_id, other = self.login("Laptop")
        light = self.pair_light()
        path = f"/api/devices/{app_id}/push"
        self.assertEqual(self.req("PUT", path, other, SUBSCRIPTION)[0], 403)
        self.assertEqual(self.req("PUT", path, light, SUBSCRIPTION)[0], 403)
        self.assertEqual(self.req("PUT", path, ADMIN, SUBSCRIPTION)[0], 204)
        self.assertEqual(self.req("PUT", f"/api/devices/{LIGHT_ID}/push", ADMIN, SUBSCRIPTION)[0], 400)
        self.assertEqual(self.req("PUT", "/api/devices/app-00000000/push", ADMIN, SUBSCRIPTION)[0], 404)
        bad = [
            {**SUBSCRIPTION, "endpoint": "http://fcm.googleapis.com/x"},
            {**SUBSCRIPTION, "endpoint": "https://"},
            {**SUBSCRIPTION, "endpoint": "https://x/" + "a" * 1000},
            {**SUBSCRIPTION, "keys": {"p256dh": "a b", "auth": "x"}},
            {**SUBSCRIPTION, "keys": {"auth": "x"}},
            {**SUBSCRIPTION, "colour": "red"},
            {"keys": SUBSCRIPTION["keys"]},
        ]
        for body in bad:
            self.assertEqual(self.req("PUT", path, token, body)[0], 400, body)

    def test_deleting_the_device_removes_its_subscription(self):
        app_id, token = self.login()
        self.req("PUT", f"/api/devices/{app_id}/push", token, SUBSCRIPTION)
        self.req("DELETE", f"/api/devices/{app_id}", token)
        self.assertEqual(self.httpd.store.push_subscriptions(), [])

    # ---- sending ----------------------------------------------------------

    def test_push_on_activation_confirmation_and_missed(self):
        app_id, _ = self.login()
        self.subscribe(app_id)
        self.fire()                                    # waiting -> firing
        path, headers, body = self.push.wait_for(1)[0]
        self.assertEqual((path, body), ("/sub/1", b""))
        self.assertEqual((headers["TTL"], headers["Urgency"], headers["Topic"]), ("3600", "high", "status"))
        self.assertRegex(headers["Authorization"], r"^vapid t=.+, k=" + self.vapid.public_key + "$")
        self.confirm()                                 # firing -> confirmed
        self.assertEqual(len(self.push.wait_for(2)), 2)
        self.fire("10:00", "11:00")                    # second reminder fires
        self.assertEqual(len(self.push.wait_for(3)), 3)
        self.clock.set_local("11:00")
        self.status()                                  # it is missed
        self.assertEqual(len(self.push.wait_for(4)), 4)

    def test_no_push_without_a_change_to_the_firing_set(self):
        app_id, _ = self.login()
        self.subscribe(app_id)
        self.clock.set_local("06:00")
        r = self.create()
        self.req("PATCH", f"/api/reminders/{r['id']}", ADMIN, {"name": "Pills"})
        self.status()
        self.confirm()                                 # nothing firing: confirms 0
        time.sleep(0.3)
        self.assertEqual(self.push.requests, [])

    def test_disable_and_delete_while_firing_push(self):
        app_id, _ = self.login()
        self.subscribe(app_id)
        r = self.fire()
        self.push.wait_for(1)
        self.req("PATCH", f"/api/reminders/{r['id']}", ADMIN, {"enabled": False})
        self.assertEqual(len(self.push.wait_for(2)), 2)
        r2 = self.fire("10:00", "11:00")
        self.push.wait_for(3)
        self.req("DELETE", f"/api/reminders/{r2['id']}", ADMIN)
        self.assertEqual(len(self.push.wait_for(4)), 4)

    def test_gone_subscription_is_removed(self):
        app_id, _ = self.login("Phone")
        other_id, _ = self.login("Laptop")
        self.subscribe(app_id, "/gone")
        self.subscribe(other_id, "/ok")
        self.push.statuses["/gone"] = 410
        self.fire()
        self.push.wait_for(2)
        deadline = time.monotonic() + 5
        while len(self.httpd.store.push_subscriptions()) > 1 and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.httpd.store.push_subscriptions(), [(other_id, self.push.url + "/ok")])

    def test_server_error_is_retried_once(self):
        app_id, _ = self.login()
        self.subscribe(app_id)
        self.push.statuses["/sub/1"] = [500, 201]
        self.fire()
        self.assertEqual(len(self.push.wait_for(2)), 2)  # retry after retry_seconds
        time.sleep(0.5)
        self.assertEqual(len(self.push.requests), 2)
        self.assertEqual(self.httpd.store.push_subscriptions(), [(app_id, self.push.url + "/sub/1")])

    def test_unreachable_push_service_does_not_break_the_api(self):
        app_id, _ = self.login()
        self.httpd.store.set_push(app_id, "http://127.0.0.1:9/nothing", "k", "a")
        self.fire()
        self.assertEqual(self.confirm()[0], 200)


if __name__ == "__main__":
    unittest.main()
