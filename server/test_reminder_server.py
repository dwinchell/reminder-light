"""Tests for reminder_server.py against docs/api.md. Run: python -m unittest -v"""

import http.client
import json
import os
import tempfile
import threading
import unittest

import reminder_server

DEVICE = "device-token-for-tests"
ADMIN = "admin-token-for-tests"


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "test.db")
        self._start()

    def _start(self):
        self.httpd = reminder_server.make_server("127.0.0.1", 0, DEVICE, ADMIN, self.db)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def _stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.httpd.store.close()
        self.thread.join()

    def tearDown(self):
        self._stop()
        self.tmp.cleanup()

    def req(self, method, path, token=None, body=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = raw if raw is not None else (json.dumps(body) if body is not None else None)
        if data is not None:
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        text = resp.read().decode()
        conn.close()
        return resp.status, (json.loads(text) if text else None)

    def put(self, state, reminder_id=None):
        body = {"state": state}
        if reminder_id is not None:
            body["reminder_id"] = reminder_id
        return self.req("PUT", "/api/light", ADMIN, body)

    def complete(self, reminder_id, token=DEVICE):
        return self.req("POST", "/api/completions", token,
                        {"reminder_id": reminder_id, "source": "button"})

    # ---- GET / PUT /api/light -------------------------------------------

    def test_initial_state_is_off(self):
        self.assertEqual(self.req("GET", "/api/light", DEVICE),
                         (200, {"state": "off", "reminder_id": None}))

    def test_put_then_get(self):
        self.assertEqual(self.put("red", "test1"), (200, {"state": "red", "reminder_id": "test1"}))
        self.assertEqual(self.req("GET", "/api/light", DEVICE),
                         (200, {"state": "red", "reminder_id": "test1"}))

    def test_reply_is_parseable_by_device_helper(self):
        # The firmware helper finds "state" then reads to the next quote; compact JSON.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.put("red", "abc123")
        conn.request("GET", "/api/light", headers={"Authorization": f"Bearer {DEVICE}"})
        self.assertEqual(conn.getresponse().read(), b'{"state":"red","reminder_id":"abc123"}')
        conn.close()

    def test_auth(self):
        self.assertEqual(self.req("GET", "/api/light")[0], 401)
        self.assertEqual(self.req("GET", "/api/light", "wrong")[0], 401)
        self.assertEqual(self.req("GET", "/api/light", ADMIN)[0], 200)
        status, body = self.req("PUT", "/api/light", DEVICE, {"state": "red"})
        self.assertEqual((status, body), (403, {"error": "admin token required"}))
        self.assertEqual(self.req("PUT", "/api/light", None, {"state": "red"})[0], 401)
        self.assertEqual(self.req("GET", "/api/completions", DEVICE)[0], 403)

    def test_bad_put_bodies(self):
        for body in ({"state": "blue"}, {}, {"state": 1},
                     {"state": "red", "reminder_id": 'has"quote'},
                     {"state": "red", "reminder_id": ""},
                     {"state": "red", "reminder_id": 5}):
            status, reply = self.req("PUT", "/api/light", ADMIN, body)
            self.assertEqual(status, 400, body)
            self.assertIn("error", reply)
        self.assertEqual(self.req("PUT", "/api/light", ADMIN, raw="not json")[0], 400)
        self.assertEqual(self.req("PUT", "/api/light", ADMIN, raw="[1]")[0], 400)

    def test_unknown_route_and_method(self):
        self.assertEqual(self.req("GET", "/nope", DEVICE)[0], 404)
        self.assertEqual(self.req("DELETE", "/api/light", ADMIN)[0], 405)

    # ---- POST /api/completions ------------------------------------------

    def test_completion_turns_light_green_and_is_idempotent(self):
        self.put("red", "meds")
        status, rec = self.complete("meds")
        self.assertEqual(status, 201)
        self.assertEqual(rec["reminder_id"], "meds")
        self.assertEqual(self.req("GET", "/api/light", DEVICE)[1]["state"], "green")
        # Device retry after a lost reply: 2xx, same record, nothing new.
        status, again = self.complete("meds")
        self.assertEqual(status, 200)
        self.assertEqual(again["id"], rec["id"])
        self.assertEqual(len(self.req("GET", "/api/completions", ADMIN)[1]["completions"]), 1)

    def test_late_retry_after_reset_is_still_duplicate(self):
        self.put("red", "meds")
        self.complete("meds")
        self.put("off")
        self.assertEqual(self.complete("meds")[0], 200)
        self.assertEqual(self.req("GET", "/api/light", DEVICE)[1]["state"], "off")
        self.assertEqual(len(self.req("GET", "/api/completions", ADMIN)[1]["completions"]), 1)

    def test_same_reminder_next_day_counts_again(self):
        self.put("red", "meds")
        self.complete("meds")
        self.put("off")
        self.put("red", "meds")          # next day, same id
        self.assertEqual(self.complete("meds")[0], 201)
        self.assertEqual(len(self.req("GET", "/api/completions", ADMIN)[1]["completions"]), 2)

    def test_resending_red_does_not_start_new_occurrence(self):
        self.put("red", "meds")
        self.complete("meds")
        self.put("red", "meds")          # light was green, so this is a new occurrence
        self.put("red", "meds")          # already red: same occurrence
        self.assertEqual(self.complete("meds")[0], 201)
        self.assertEqual(self.complete("meds")[0], 200)

    def test_empty_reminder_id(self):
        self.put("red")                  # no id
        self.assertEqual(self.req("GET", "/api/light", DEVICE)[1],
                         {"state": "red", "reminder_id": None})
        self.assertEqual(self.complete("")[0], 201)
        self.assertEqual(self.req("GET", "/api/light", DEVICE)[1]["state"], "green")
        self.assertEqual(self.complete("")[0], 200)

    def test_completion_for_other_reminder_does_not_change_light(self):
        self.put("red", "a")
        self.assertEqual(self.complete("b")[0], 201)
        self.assertEqual(self.req("GET", "/api/light", DEVICE)[1]["state"], "red")
        self.assertEqual(self.complete("b")[0], 200)

    def test_bad_completion_bodies(self):
        self.assertEqual(self.req("POST", "/api/completions", DEVICE, {"source": "button"})[0], 400)
        self.assertEqual(self.req("POST", "/api/completions", DEVICE, {"reminder_id": 'x"y'})[0], 400)
        self.assertEqual(self.req("POST", "/api/completions", DEVICE, raw="")[0], 400)
        self.assertEqual(self.req("POST", "/api/completions", None, {"reminder_id": "a"})[0], 401)

    def test_completions_list_and_limit(self):
        for i in range(3):
            self.put("red", f"r{i}")
            self.complete(f"r{i}")
        status, body = self.req("GET", "/api/completions?limit=2", ADMIN)
        self.assertEqual(status, 200)
        self.assertEqual([c["reminder_id"] for c in body["completions"]], ["r2", "r1"])
        self.assertTrue(body["completions"][0]["completed_at"].endswith("Z"))
        self.assertEqual(self.req("GET", "/api/completions?limit=0", ADMIN)[0], 400)
        self.assertEqual(self.req("GET", "/api/completions?limit=x", ADMIN)[0], 400)

    # ---- persistence and config -----------------------------------------

    def test_state_survives_restart(self):
        self.put("red", "persist")
        self.complete("persist")
        self._stop()
        self._start()
        self.assertEqual(self.req("GET", "/api/light", DEVICE)[1],
                         {"state": "green", "reminder_id": "persist"})
        self.assertEqual(self.complete("persist")[0], 200)

    def test_config_validation(self):
        with self.assertRaises(ValueError):
            reminder_server.make_server("127.0.0.1", 0, "", ADMIN, self.db)
        with self.assertRaises(ValueError):
            reminder_server.make_server("127.0.0.1", 0, "same", "same", self.db)


if __name__ == "__main__":
    unittest.main()
