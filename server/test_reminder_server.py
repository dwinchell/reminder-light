"""Tests for reminder_server.py against docs/api-v2.md and docs/openapi.yaml.

Run: python -m unittest -v
"""

import http.client
import json
import os
import re
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone

import reminder_server

ADMIN = "admin-token-for-tests"
ENROLL = "enrollment-token-for-tests"
PASSWORD = "password-for-tests"
LIGHT_ID = "rl-a1b2c3d4e5f6"

UTC = timezone.utc


class FakeClock:
    """Wall clock the tests move by hand. Starts 2026-12-08 05:00 New York (10:00 UTC)."""

    def __init__(self):
        self.t = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
        self.mono = 0.0

    def __call__(self):
        return self.t

    def monotonic(self):
        return self.mono

    def set_local(self, hhmm, day=8):
        """Set the time to HH:MM in New York (UTC-5 in December) on 2026-12-<day>."""
        h, m = map(int, hhmm.split(":"))
        self.t = datetime(2026, 12, day, h, m, tzinfo=UTC) + timedelta(hours=5)

    def advance(self, **kw):
        self.t += timedelta(**kw)


class ServerTestBase(unittest.TestCase):
    """A server on a free port with a fake clock, and request helpers. No tests."""

    vapid = None  # set to a reminder_server.Vapid to turn push on

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "test.db")
        self.clock = FakeClock()
        self._start()

    def _start(self):
        self.httpd = reminder_server.make_server(
            "127.0.0.1", 0, ADMIN, ENROLL, PASSWORD, self.db,
            clock=self.clock, monotonic=self.clock.monotonic, vapid=self.vapid)
        if self.httpd.push_sender is not None:
            self.httpd.push_sender.retry_seconds = 0.3
            self.httpd.push_sender.start()
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def _stop(self):
        if self.httpd.push_sender is not None:
            self.httpd.push_sender.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.httpd.store.close()
        self.thread.join()

    def tearDown(self):
        self._stop()
        self.tmp.cleanup()

    # ---- helpers --------------------------------------------------------

    def raw_req(self, method, path, token=None, body=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = raw if raw is not None else (json.dumps(body) if body is not None else None)
        if data is not None:
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        payload = resp.read()
        conn.close()
        return resp.status, payload

    def req(self, method, path, token=None, body=None, raw=None):
        status, payload = self.raw_req(method, path, token, body, raw)
        text = payload.decode()
        return status, (json.loads(text) if text else None)

    def create(self, begin="07:00", end="09:00", **fields):
        body = {"name": "Meds", "begin_time": begin, "end_time": end}
        body.update(fields)
        status, reminder = self.req("POST", "/api/reminders", ADMIN, body)
        self.assertEqual(status, 201, reminder)
        return reminder

    def status(self, token=ADMIN):
        return self.req("GET", "/api/status", token)[1]["status"]

    def reminder(self, rid):
        return self.req("GET", f"/api/reminders/{rid}", ADMIN)[1]

    def events(self, query=""):
        status, body = self.req("GET", "/api/events" + query, ADMIN)
        self.assertEqual(status, 200, body)
        return body["events"]

    def confirm(self, device_id="cli", token=ADMIN):
        return self.req("POST", "/api/confirmations", token, {"device_id": device_id})

    def pair_light(self, device_id=LIGHT_ID):
        self.assertEqual(self.req("POST", "/api/devices/claims", ENROLL, {"device_id": device_id}),
                         (202, {"status": "pending"}))
        status, _ = self.req("POST", f"/api/devices/{device_id}/approve", ADMIN, {"name": "Desk"})
        self.assertEqual(status, 200)
        status, body = self.req("POST", "/api/devices/claims", ENROLL, {"device_id": device_id})
        self.assertEqual(status, 200)
        return body["token"]

    def login(self, name="Phone"):
        status, body = self.req("POST", "/api/sessions", None, {"password": PASSWORD, "name": name})
        self.assertEqual(status, 201, body)
        return body["device_id"], body["token"]

    def fire(self, begin="07:00", end="09:00"):
        """Create a reminder before its window and move the clock into the window."""
        self.clock.set_local("06:00")
        r = self.create(begin, end)
        self.clock.set_local(begin)
        self.assertEqual(self.status(), "firing")
        return r


class ServerTest(ServerTestBase):
    # ---- reminders CRUD -------------------------------------------------

    def test_create_defaults_and_shape(self):
        r = self.create()
        self.assertRegex(r["id"], r"^rem-[0-9a-f]{8}$")
        self.assertEqual(r, {
            "id": r["id"], "name": "Meds", "description": "", "enabled": True,
            "begin_time": "07:00", "end_time": "09:00", "timezone": "America/New_York",
            "active": False, "state": "waiting",
        })
        self.assertEqual(self.reminder(r["id"]), r)

    def test_list_is_ordered_by_begin_time(self):
        self.create("20:00", "21:00", name="Evening")
        self.create("07:00", "08:00", name="Morning")
        status, body = self.req("GET", "/api/reminders", ADMIN)
        self.assertEqual(status, 200)
        self.assertEqual([r["name"] for r in body["reminders"]], ["Morning", "Evening"])

    def test_create_validation(self):
        bad = [
            {"begin_time": "07:00", "end_time": "09:00"},                       # no name
            {"name": "x", "end_time": "09:00"},                                 # no begin
            {"name": "", "begin_time": "07:00", "end_time": "09:00"},
            {"name": "x" * 101, "begin_time": "07:00", "end_time": "09:00"},
            {"name": "x", "begin_time": "7:00", "end_time": "09:00"},
            {"name": "x", "begin_time": "24:00", "end_time": "09:00"},
            {"name": "x", "begin_time": "07:00", "end_time": "07:00"},          # equal
            {"name": "x", "begin_time": "07:00", "end_time": "09:00", "enabled": 1},
            {"name": "x", "begin_time": "07:00", "end_time": "09:00", "timezone": "Mars/Base"},
            {"name": "x", "begin_time": "07:00", "end_time": "09:00", "timezone": ""},
            {"name": "x", "begin_time": "07:00", "end_time": "09:00", "description": "d" * 1001},
            {"name": "x", "begin_time": "07:00", "end_time": "09:00", "state": "firing"},  # read-only
            {"name": "x", "begin_time": "07:00", "end_time": "09:00", "id": "rem-00000000"},
        ]
        for body in bad:
            status, reply = self.req("POST", "/api/reminders", ADMIN, body)
            self.assertEqual(status, 400, body)
            self.assertIn("error", reply)
        self.assertEqual(self.req("POST", "/api/reminders", ADMIN, raw="not json")[0], 400)
        self.assertEqual(self.req("POST", "/api/reminders", ADMIN, raw="[1]")[0], 400)

    def test_patch_changes_only_sent_fields(self):
        r = self.create(description="two pills")
        status, r2 = self.req("PATCH", f"/api/reminders/{r['id']}", ADMIN, {"name": "Pills"})
        self.assertEqual(status, 200)
        self.assertEqual(r2, dict(r, name="Pills"))
        for body in ({}, {"end_time": "07:00"}, {"enabled": "no"}, {"bogus": 1}):
            self.assertEqual(self.req("PATCH", f"/api/reminders/{r['id']}", ADMIN, body)[0], 400, body)
        self.assertEqual(self.req("PATCH", "/api/reminders/rem-00000000", ADMIN, {"name": "x"})[0], 404)

    def test_delete_reminder_keeps_events(self):
        r = self.fire()
        self.assertEqual(self.raw_req("DELETE", f"/api/reminders/{r['id']}", ADMIN), (204, b""))
        self.assertEqual(self.req("GET", f"/api/reminders/{r['id']}", ADMIN)[0], 404)
        self.assertEqual(self.req("DELETE", f"/api/reminders/{r['id']}", ADMIN)[0], 404)
        self.assertEqual([e["type"] for e in self.events()], ["activation"])
        self.assertEqual(self.status(), "waiting")

    def test_unknown_reminder_ids(self):
        for rid in ("rem-00000000", "nope", "rem-XYZ"):
            self.assertEqual(self.req("GET", f"/api/reminders/{rid}", ADMIN)[0], 404, rid)

    # ---- windows, states and events -------------------------------------

    def test_full_cycle_confirmed(self):
        r = self.fire()
        rr = self.reminder(r["id"])
        self.assertEqual((rr["state"], rr["active"]), ("firing", True))
        self.clock.advance(minutes=5)
        self.assertEqual(self.confirm("cli"), (200, {"confirmed": 1}))
        self.assertEqual(self.status(), "confirmed")
        self.assertEqual(self.confirm("cli"), (200, {"confirmed": 0}))   # retry is safe
        self.clock.set_local("09:00")                                     # window end
        self.assertEqual(self.status(), "waiting")
        self.assertEqual(self.reminder(r["id"])["state"], "waiting")
        evs = self.events()
        self.assertEqual([(e["type"], e["occurred_at"], e["device_id"]) for e in evs], [
            ("confirmation", "2026-12-08T12:05:00Z", "cli"),
            ("activation", "2026-12-08T12:00:00Z", None),
        ])
        self.assertTrue(all(e["reminder_id"] == r["id"] for e in evs))

    def test_missed_carries_window_end_even_when_noticed_late(self):
        self.fire()
        self.clock.set_local("11:30")
        self.assertEqual(self.status(), "waiting")
        evs = self.events()
        self.assertEqual([(e["type"], e["occurred_at"]) for e in evs], [
            ("missed", "2026-12-08T14:00:00Z"),
            ("activation", "2026-12-08T12:00:00Z"),
        ])
        # No late confirmation.
        self.assertEqual(self.confirm(), (200, {"confirmed": 0}))

    def test_activation_carries_window_start_when_noticed_late(self):
        self.clock.set_local("06:00")
        self.create()
        self.clock.set_local("08:15")
        self.assertEqual(self.status(), "firing")
        self.assertEqual(self.events()[0]["occurred_at"], "2026-12-08T12:00:00Z")

    def test_fires_again_next_day(self):
        self.fire()
        self.confirm()
        self.clock.set_local("07:00", day=9)
        self.assertEqual(self.status(), "firing")
        self.assertEqual([e["type"] for e in self.events()],
                         ["activation", "confirmation", "activation"])

    def test_missed_then_next_window_in_one_check(self):
        # Nobody asked between yesterday's window and today's: both boundaries applied.
        self.fire()
        self.clock.set_local("07:30", day=9)
        self.assertEqual(self.status(), "firing")
        self.assertEqual([(e["type"], e["occurred_at"]) for e in self.events()], [
            ("activation", "2026-12-09T12:00:00Z"),
            ("missed", "2026-12-08T14:00:00Z"),
            ("activation", "2026-12-08T12:00:00Z"),
        ])

    def test_window_crossing_midnight(self):
        self.clock.set_local("21:00")
        r = self.create("22:00", "02:00")
        self.clock.set_local("23:00")
        self.assertEqual(self.status(), "firing")
        self.clock.set_local("01:59", day=9)
        self.assertEqual(self.reminder(r["id"])["state"], "firing")
        self.clock.set_local("02:00", day=9)
        self.assertEqual(self.status(), "waiting")
        self.assertEqual(self.events()[0]["occurred_at"], "2026-12-09T07:00:00Z")

    def test_active_inside_crossing_window_after_midnight(self):
        self.clock.set_local("01:00")
        r = self.create("22:00", "02:00")
        rr = self.reminder(r["id"])
        self.assertEqual((rr["active"], rr["state"]), (True, "waiting"))  # created mid-window

    def test_window_end_is_exclusive_and_start_inclusive(self):
        self.clock.set_local("06:59")
        r = self.create()
        self.assertFalse(self.reminder(r["id"])["active"])
        self.clock.set_local("07:00")
        self.assertTrue(self.reminder(r["id"])["active"])
        self.clock.set_local("09:00")
        self.assertFalse(self.reminder(r["id"])["active"])

    def test_local_time_survives_dst_change(self):
        # 2027-03-14 New York moves to UTC-4. A 07:00 reminder starts at 11:00 UTC.
        self.clock.t = datetime(2027, 3, 14, 10, 0, tzinfo=UTC)   # 06:00 EDT
        self.create()
        self.clock.t = datetime(2027, 3, 14, 11, 0, tzinfo=UTC)   # 07:00 EDT
        self.assertEqual(self.status(), "firing")

    def test_other_timezone(self):
        self.clock.t = datetime(2026, 12, 8, 6, 0, tzinfo=UTC)
        self.create("07:00", "09:00", timezone="Europe/London")
        self.clock.t = datetime(2026, 12, 8, 7, 0, tzinfo=UTC)
        self.assertEqual(self.status(), "firing")

    def test_created_mid_window_does_not_fire(self):
        self.clock.set_local("08:00")
        r = self.create()
        self.assertEqual(self.status(), "waiting")
        self.assertTrue(self.reminder(r["id"])["active"])
        self.assertEqual(self.events(), [])

    # ---- edits ----------------------------------------------------------

    def test_enable_mid_window_does_not_fire(self):
        self.clock.set_local("06:00")
        r = self.create(enabled=False)
        self.clock.set_local("07:30")
        self.assertEqual(self.status(), "waiting")
        self.req("PATCH", f"/api/reminders/{r['id']}", ADMIN, {"enabled": True})
        self.assertEqual(self.status(), "waiting")
        self.clock.set_local("07:00", day=9)
        self.assertEqual(self.status(), "firing")

    def test_disabled_reminder_never_fires_or_writes_events(self):
        self.clock.set_local("06:00")
        r = self.create(enabled=False)
        self.clock.set_local("10:00", day=9)
        self.assertEqual(self.status(), "waiting")
        self.assertFalse(self.reminder(r["id"])["active"])
        self.assertEqual(self.events(), [])

    def test_disable_while_firing_sets_waiting_without_event(self):
        r = self.fire()
        status, rr = self.req("PATCH", f"/api/reminders/{r['id']}", ADMIN, {"enabled": False})
        self.assertEqual((rr["state"], rr["active"]), ("waiting", False))
        self.clock.set_local("10:00")
        self.assertEqual(self.status(), "waiting")
        self.assertEqual([e["type"] for e in self.events()], ["activation"])

    def test_time_edit_moving_now_outside_window(self):
        r = self.fire()
        status, rr = self.req("PATCH", f"/api/reminders/{r['id']}", ADMIN,
                              {"begin_time": "10:00", "end_time": "11:00"})
        self.assertEqual(rr["state"], "waiting")
        self.assertEqual([e["type"] for e in self.events()], ["activation"])
        # The new window fires normally when it opens.
        self.clock.set_local("10:00")
        self.assertEqual(self.status(), "firing")

    def test_time_edit_keeping_now_inside_window(self):
        r = self.fire()
        status, rr = self.req("PATCH", f"/api/reminders/{r['id']}", ADMIN, {"end_time": "12:00"})
        self.assertEqual(rr["state"], "firing")
        self.clock.set_local("10:00")                       # old end passed, new end not
        self.assertEqual(self.status(), "firing")
        self.clock.set_local("12:00")
        self.assertEqual(self.status(), "waiting")
        self.assertEqual(self.events()[0]["occurred_at"], "2026-12-08T17:00:00Z")

    def test_time_edit_into_window_does_not_fire(self):
        self.clock.set_local("08:00")
        r = self.create("10:00", "11:00")
        self.req("PATCH", f"/api/reminders/{r['id']}", ADMIN, {"begin_time": "07:30"})
        self.assertEqual(self.status(), "waiting")

    def test_name_edit_while_firing_keeps_state(self):
        r = self.fire()
        self.req("PATCH", f"/api/reminders/{r['id']}", ADMIN, {"name": "New"})
        self.assertEqual(self.status(), "firing")

    # ---- aggregate status -----------------------------------------------

    def test_aggregate_status(self):
        self.assertEqual(self.status(), "waiting")                # no reminders
        self.clock.set_local("06:00")
        self.create("07:00", "09:00")
        self.create("07:00", "08:00")
        self.clock.set_local("07:00")
        self.assertEqual(self.status(), "firing")
        self.assertEqual(self.confirm(), (200, {"confirmed": 2}))
        self.assertEqual(self.status(), "confirmed")
        self.clock.set_local("08:30")                              # one window ended
        self.assertEqual(self.status(), "confirmed")
        self.clock.set_local("09:00")
        self.assertEqual(self.status(), "waiting")

    def test_status_firing_beats_confirmed(self):
        self.clock.set_local("06:00")
        self.create("07:00", "09:00")
        self.create("08:00", "09:00")
        self.clock.set_local("07:00")
        self.confirm()
        self.clock.set_local("08:00")
        self.assertEqual(self.status(), "firing")

    def test_status_reply_is_flat_and_compact(self):
        self.assertEqual(self.raw_req("GET", "/api/status", ADMIN), (200, b'{"status":"waiting"}'))
        self.assertEqual(self.raw_req("POST", "/api/confirmations", ADMIN, {"device_id": "cli"}),
                         (200, b'{"confirmed":0}'))

    def test_status_error_on_database_fault(self):
        def broken():
            raise sqlite3.OperationalError("disk I/O error")
        self.httpd.store.status = broken
        self.assertEqual(self.req("GET", "/api/status", ADMIN), (200, {"status": "error"}))

    # ---- events listing -------------------------------------------------

    def test_event_filters(self):
        a = self.fire()
        self.clock.set_local("06:00", day=9)
        b = self.create("08:00", "09:00", name="B")
        self.clock.set_local("08:00", day=9)
        self.status()
        light = self.pair_light()
        self.confirm(LIGHT_ID, light)
        ids = lambda evs: [(e["reminder_id"], e["type"]) for e in evs]
        self.assertEqual(ids(self.events(f"?reminder_id={b['id']}")),
                         [(b["id"], "confirmation"), (b["id"], "activation")])
        self.assertEqual(len(self.events("?type=confirmation")), 2)       # a (day 9) and b
        self.assertEqual(len(self.events(f"?device_id={LIGHT_ID}")), 2)
        self.assertEqual(ids(self.events("?type=missed")), [(a["id"], "missed")])
        self.assertEqual(len(self.events("?since=2026-12-09T00:00:00Z")), 4)
        self.assertEqual(len(self.events("?until=2026-12-09T00:00:00Z")), 2)
        self.assertEqual(len(self.events("?since=2026-12-08T19:00:00-05:00&type=activation")), 2)
        self.assertEqual(len(self.events("?limit=1")), 1)

    def test_event_query_validation(self):
        for q in ("?limit=0", "?limit=501", "?limit=x", "?type=fired", "?reminder_id=nope",
                  "?since=yesterday", "?since=2026-12-08T00:00:00", "?device_id=a%20b",
                  "?color=red", "?limit=1&limit=2"):
            status, body = self.req("GET", "/api/events" + q, ADMIN)
            self.assertEqual(status, 400, q)
            self.assertIn("error", body)

    # ---- auth and token rights ------------------------------------------

    def test_no_or_wrong_token(self):
        for method, path in (("GET", "/api/status"), ("GET", "/api/reminders"),
                             ("GET", "/api/events"), ("GET", "/api/devices")):
            self.assertEqual(self.req(method, path)[0], 401, path)
            self.assertEqual(self.req(method, path, "wrong")[0], 401, path)

    def test_light_rights(self):
        light = self.pair_light()
        r = self.create()
        self.assertEqual(self.req("GET", "/api/status", light)[0], 200)
        self.assertEqual(self.req("GET", "/api/reminders", light)[0], 200)
        self.assertEqual(self.req("GET", f"/api/reminders/{r['id']}", light)[0], 200)
        self.assertEqual(self.confirm(LIGHT_ID, light)[0], 200)
        forbidden = [
            ("POST", "/api/reminders", {"name": "x", "begin_time": "01:00", "end_time": "02:00"}),
            ("PATCH", f"/api/reminders/{r['id']}", {"name": "x"}),
            ("DELETE", f"/api/reminders/{r['id']}", None),
            ("GET", "/api/events", None),
            ("GET", "/api/devices", None),
            ("POST", f"/api/devices/{LIGHT_ID}/approve", {"name": "x"}),
            ("DELETE", f"/api/devices/{LIGHT_ID}", None),
            ("POST", "/api/devices/claims", {"device_id": LIGHT_ID}),
        ]
        for method, path, body in forbidden:
            self.assertEqual(self.req(method, path, light, body)[0], 403, (method, path))

    def test_enrollment_token_only_claims(self):
        for method, path in (("GET", "/api/status"), ("GET", "/api/reminders"),
                             ("GET", "/api/devices")):
            self.assertEqual(self.req(method, path, ENROLL)[0], 403, path)
        self.assertEqual(self.confirm("x", ENROLL)[0], 403)

    def test_admin_and_app_cannot_claim(self):
        _, app = self.login()
        for token in (ADMIN, app):
            self.assertEqual(self.req("POST", "/api/devices/claims", token,
                                      {"device_id": LIGHT_ID})[0], 403)

    def test_confirm_only_as_own_device(self):
        self.fire()
        light = self.pair_light()
        app_id, app = self.login()
        self.assertEqual(self.confirm("rl-000000000000", light)[0], 403)
        self.assertEqual(self.confirm(LIGHT_ID, app)[0], 403)
        self.assertEqual(self.confirm(app_id, app), (200, {"confirmed": 1}))
        self.assertEqual(self.events("?type=confirmation")[0]["device_id"], app_id)

    def test_confirm_validation(self):
        for body in ({}, {"device_id": ""}, {"device_id": "a b"}, {"device_id": 5},
                     {"device_id": "x" * 65}, {"device_id": "cli", "extra": 1}):
            self.assertEqual(self.req("POST", "/api/confirmations", ADMIN, body)[0], 400, body)

    def test_unknown_route_and_method(self):
        self.assertEqual(self.req("GET", "/nope", ADMIN)[0], 404)
        self.assertEqual(self.req("GET", "/api/light", ADMIN)[0], 404)          # v1 is gone
        self.assertEqual(self.req("DELETE", "/api/status", ADMIN)[0], 405)
        self.assertEqual(self.req("PUT", "/api/reminders", ADMIN, {})[0], 405)

    def test_body_limit(self):
        status, _ = self.req("POST", "/api/reminders", ADMIN,
                             {"name": "x" * 5000, "begin_time": "01:00", "end_time": "02:00"})
        self.assertEqual(status, 413)

    # ---- pairing --------------------------------------------------------

    def test_pairing_flow(self):
        claim = lambda: self.req("POST", "/api/devices/claims", ENROLL, {"device_id": LIGHT_ID})
        self.assertEqual(claim(), (202, {"status": "pending"}))
        self.assertEqual(claim(), (202, {"status": "pending"}))
        devices = self.req("GET", "/api/devices", ADMIN)[1]["devices"]
        self.assertEqual(devices, [{"id": LIGHT_ID, "kind": "light", "name": None, "status": "pending",
                                    "created_at": "2026-12-08T10:00:00Z", "last_seen_at": None,
                                "push": False}])
        status, dev = self.req("POST", f"/api/devices/{LIGHT_ID}/approve", ADMIN, {"name": "Desk"})
        self.assertEqual((status, dev["status"], dev["name"]), (200, "approved", "Desk"))
        self.assertEqual(self.req("POST", f"/api/devices/{LIGHT_ID}/approve", ADMIN,
                                  {"name": "Desk"})[0], 409)
        status, body = claim()
        self.assertEqual((status, body["status"]), (200, "approved"))
        token = body["token"]
        self.assertRegex(token, r"^[0-9a-f]{64}$")
        self.assertEqual(claim()[0], 409)                              # delivered once
        self.clock.advance(minutes=1)
        self.assertEqual(self.req("GET", "/api/status", token)[0], 200)
        dev = self.req("GET", "/api/devices", ADMIN)[1]["devices"][0]
        self.assertEqual(dev["last_seen_at"], "2026-12-08T10:01:00Z")

    def test_claim_reply_is_flat(self):
        self.assertEqual(self.raw_req("POST", "/api/devices/claims", ENROLL, {"device_id": LIGHT_ID}),
                         (202, b'{"status":"pending"}'))

    def test_token_is_stored_only_as_hash(self):
        token = self.pair_light()
        _, app = self.login()
        with open(self.db, "rb") as f:
            data = f.read()
        self.assertNotIn(token.encode(), data)
        self.assertNotIn(app.encode(), data)

    def test_delete_device_revokes_and_allows_repairing(self):
        token = self.pair_light()
        self.fire()
        self.confirm(LIGHT_ID, token)
        self.assertEqual(self.raw_req("DELETE", f"/api/devices/{LIGHT_ID}", ADMIN), (204, b""))
        self.assertEqual(self.req("GET", "/api/status", token)[0], 401)
        self.assertEqual(self.req("DELETE", f"/api/devices/{LIGHT_ID}", ADMIN)[0], 404)
        self.assertEqual(self.events("?type=confirmation")[0]["device_id"], LIGHT_ID)
        new_token = self.pair_light()
        self.assertNotEqual(new_token, token)
        self.assertEqual(self.req("GET", "/api/status", new_token)[0], 200)

    def test_reject_pending_light(self):
        self.req("POST", "/api/devices/claims", ENROLL, {"device_id": LIGHT_ID})
        self.assertEqual(self.req("DELETE", f"/api/devices/{LIGHT_ID}", ADMIN)[0], 204)
        self.assertEqual(self.req("GET", "/api/devices", ADMIN)[1]["devices"], [])

    def test_pairing_validation(self):
        for body in ({}, {"device_id": "rl-ABCDEF123456"}, {"device_id": "rl-123"},
                     {"device_id": "app-12345678"}, {"device_id": LIGHT_ID, "x": 1}):
            self.assertEqual(self.req("POST", "/api/devices/claims", ENROLL, body)[0], 400, body)
        self.assertEqual(self.req("POST", f"/api/devices/{LIGHT_ID}/approve", ADMIN,
                                  {"name": "x"})[0], 404)
        self.req("POST", "/api/devices/claims", ENROLL, {"device_id": LIGHT_ID})
        for body in ({}, {"name": ""}, {"name": "x", "y": 1}):
            self.assertEqual(self.req("POST", f"/api/devices/{LIGHT_ID}/approve", ADMIN, body)[0],
                             400, body)

    # ---- sessions (app login) -------------------------------------------

    def test_login_creates_app_device(self):
        app_id, token = self.login("Phone")
        self.assertRegex(app_id, r"^app-[0-9a-f]{8}$")
        self.assertRegex(token, r"^[0-9a-f]{64}$")
        devices = self.req("GET", "/api/devices", token)[1]["devices"]
        self.assertEqual([(d["id"], d["kind"], d["name"], d["status"]) for d in devices],
                         [(app_id, "app", "Phone", "approved")])
        self.assertEqual(devices[0]["last_seen_at"], "2026-12-08T10:00:00Z")
        # App can do admin-level reminder work.
        self.assertEqual(self.req("POST", "/api/reminders", token,
                                  {"name": "x", "begin_time": "01:00", "end_time": "02:00"})[0], 201)
        # Logging out: delete own device.
        self.assertEqual(self.req("DELETE", f"/api/devices/{app_id}", token)[0], 204)
        self.assertEqual(self.req("GET", "/api/status", token)[0], 401)

    def test_login_wrong_password_and_rate_limit(self):
        wrong = {"password": "nope", "name": "Phone"}
        for _ in range(reminder_server.LOGIN_MAX_FAILURES):
            self.assertEqual(self.req("POST", "/api/sessions", None, wrong)[0], 401)
        right = {"password": PASSWORD, "name": "Phone"}
        self.assertEqual(self.req("POST", "/api/sessions", None, right)[0], 429)
        self.clock.mono += reminder_server.LOGIN_WINDOW_SECONDS + 1
        self.assertEqual(self.req("POST", "/api/sessions", None, right)[0], 201)

    def test_login_validation(self):
        for body in ({}, {"password": PASSWORD}, {"name": "x"}, {"password": "", "name": "x"},
                     {"password": PASSWORD, "name": ""}, {"password": PASSWORD, "name": "x", "y": 1}):
            self.assertEqual(self.req("POST", "/api/sessions", None, body)[0], 400, body)

    # ---- persistence, scheduler and config ------------------------------

    def test_state_survives_restart(self):
        r = self.fire()
        token = self.pair_light()
        self._stop()
        self._start()
        self.assertEqual(self.reminder(r["id"])["state"], "firing")
        self.assertEqual(self.req("GET", "/api/status", token), (200, {"status": "firing"}))

    def test_scheduler_ticks_without_requests(self):
        self.clock.set_local("06:00")
        self.create()
        self.clock.set_local("07:00")
        scheduler = reminder_server.Scheduler(self.httpd.store, interval=0.01)
        scheduler.start()
        try:
            for _ in range(200):
                if self.httpd.store._db.execute("SELECT COUNT(*) FROM events").fetchone()[0]:
                    break
                threading.Event().wait(0.01)
        finally:
            scheduler.stop()
        self.assertEqual([e["type"] for e in self.events()], ["activation"])

    def test_config_validation(self):
        for args in (("", ENROLL, PASSWORD), (ADMIN, "", PASSWORD), (ADMIN, ENROLL, ""),
                     ("same", "same", PASSWORD)):
            with self.assertRaises(ValueError):
                reminder_server.make_server("127.0.0.1", 0, *args, self.db)


class WindowTest(unittest.TestCase):
    """latest_window() on its own."""

    def w(self, begin, end, now):
        s, e = reminder_server.latest_window(begin, end, "America/New_York", now)
        return reminder_server.fmt_utc(s), reminder_server.fmt_utc(e)

    def test_same_day(self):
        now = datetime(2026, 12, 8, 13, 0, tzinfo=UTC)    # 08:00 local
        self.assertEqual(self.w("07:00", "09:00", now), ("2026-12-08T12:00:00Z", "2026-12-08T14:00:00Z"))

    def test_before_today_window_gives_yesterday(self):
        now = datetime(2026, 12, 8, 11, 0, tzinfo=UTC)    # 06:00 local
        self.assertEqual(self.w("07:00", "09:00", now), ("2026-12-07T12:00:00Z", "2026-12-07T14:00:00Z"))

    def test_crossing_midnight(self):
        now = datetime(2026, 12, 9, 6, 0, tzinfo=UTC)     # 01:00 local on the 9th
        self.assertEqual(self.w("22:00", "02:00", now), ("2026-12-09T03:00:00Z", "2026-12-09T07:00:00Z"))


if __name__ == "__main__":
    unittest.main()
