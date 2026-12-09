"""Integration test: the real sketch, compiled for the PC, against the real server.

ReminderLight.ino is compiled unchanged with g++ against the fake Arduino layer in this
folder (Arduino.h, WiFi.h, HTTPClient.h, sim.cpp). The test starts server/reminder_server.py
on a free local port, runs the simulated device as a child process and drives it over
stdin: advance the virtual clock, press the button, drop Wi-Fi, reboot. The server's
clock is a fake the test sets, so reminder windows open and close on demand.

Run from the repo root (needs g++ on PATH, or set CXX):

    python -m unittest discover -s arduino/sim -v

What this covers and what it does not: docs/testing.md, "Simulated device".
"""

import http.client
import json
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
SKETCH = REPO / "arduino" / "ReminderLight" / "ReminderLight.ino"
BUILD_DIR = HERE / "build"
EXE = BUILD_DIR / ("reminder_light_sim.exe" if os.name == "nt" else "reminder_light_sim")

sys.path.insert(0, str(REPO / "server"))
import reminder_server  # noqa: E402

ADMIN = "admin-token-for-sim"
ENROLL = "enrollment-token-for-sim"
PASSWORD = "password-for-sim"
MAC = "a1b2c3d4e5f6"
LIGHT_ID = "rl-" + MAC
TZ = ZoneInfo("America/New_York")

POLL_MS = 10_000   # POLL_INTERVAL_MS in the sketch
RETRY_MS = 5_000   # RETRY_INTERVAL_MS in the sketch
CLAIM_MS = 10_000  # CLAIM_INTERVAL_MS in the sketch

# Appended to the sketch copy so sim.cpp can find the pins without redefining them.
FOOTER = """
// ---- appended by arduino/sim/test_integration.py ----
int sim_pin_red() { return PIN_RED; }
int sim_pin_green() { return PIN_GREEN; }
int sim_pin_button() { return PIN_BUTTON; }
"""


def build_firmware() -> Path:
    """Compile the sketch + fake Arduino layer into EXE. Returns its path."""
    cxx = os.environ.get("CXX") or shutil.which("g++")
    if not cxx:
        raise unittest.SkipTest("g++ not found (install it or set CXX)")
    BUILD_DIR.mkdir(exist_ok=True)
    sketch_cpp = BUILD_DIR / "ReminderLight.cpp"
    sketch_cpp.write_text(
        '#include "Arduino.h"\n'
        f'#line 1 "{SKETCH.as_posix()}"\n'
        + SKETCH.read_text(encoding="utf-8")
        + FOOTER,
        encoding="utf-8",
    )
    # Quote-includes search the including file's folder first, so the sketch copy picks
    # up this fake secrets.h and never the real (gitignored) one next to the sketch.
    shutil.copyfile(HERE / "sim_secrets.h", BUILD_DIR / "secrets.h")
    cmd = [cxx, "-std=c++17", "-O1", "-Wall", "-I", str(HERE),
           "-o", str(EXE), str(sketch_cpp), str(HERE / "sim.cpp")]
    if os.name == "nt":
        cmd += ["-static", "-lws2_32"]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"firmware build failed:\n{' '.join(cmd)}\n{result.stderr}")
    return EXE


def setUpModule():
    build_firmware()


class Device:
    """The simulated board as a child process."""

    OK = re.compile(r"^@ok t=(\d+) red=(\d) green=(\d)$")

    def __init__(self, server_url: str, nvs_file: str, enrollment: str = ENROLL, mac: str = MAC):
        env = dict(os.environ, SIM_SERVER_URL=server_url, SIM_ENROLLMENT_TOKEN=enrollment,
                   SIM_NVS_FILE=nvs_file, SIM_MAC=mac)
        self.proc = subprocess.Popen(
            [str(EXE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, env=env, bufsize=1,
        )
        self.lines: queue.Queue = queue.Queue()
        self.serial: list[str] = []   # everything the device printed, for assertions
        threading.Thread(target=self._pump, daemon=True).start()
        self.status = self._wait_ok()  # setup() finished

    def _pump(self):
        for line in self.proc.stdout:
            self.lines.put(line.rstrip("\n"))
        self.lines.put(None)

    def _wait_ok(self, timeout=60):
        while True:
            try:
                line = self.lines.get(timeout=timeout)
            except queue.Empty:
                raise AssertionError("device did not answer:\n" + self.log()) from None
            if line is None:
                raise AssertionError("device exited:\n" + self.log())
            m = self.OK.match(line)
            if m:
                t, red, green = (int(x) for x in m.groups())
                return {"t": t, "red": red, "green": green}
            if line.startswith("@err"):
                raise AssertionError(line)
            self.serial.append(line)

    def cmd(self, line: str) -> dict:
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        self.status = self._wait_ok()
        return self.status

    def run(self, ms: int) -> dict:
        return self.cmd(f"run {ms}")

    def press(self, hold_ms: int = 100) -> None:
        """Press and hold the button, then release."""
        self.cmd("button down")
        self.run(hold_ms)
        self.cmd("button up")
        self.run(50)

    LED = re.compile(r"^\[led\] t=(\d+) red=(\d) green=(\d)$")

    # LED patterns (docs/firmware.md, "Behavior"): the set of (red, green) shown in turn.
    PATTERNS = {
        frozenset({(0, 1)}): "waiting",             # steady green
        frozenset({(1, 0), (0, 0)}): "firing",      # blinking red
        frozenset({(0, 1), (0, 0)}): "confirmed",   # blinking green
        frozenset({(1, 1), (0, 0)}): "error",       # both blinking together
        frozenset({(1, 0), (0, 1)}): "pairing",     # red and green in turn
    }

    def pattern(self, ms: int = 2_100) -> str:
        """Watch the LEDs for ms of virtual time and name the pattern they show."""
        start = len(self.serial)
        self.cmd("trace on")
        self.run(ms)
        self.cmd("trace off")
        seen = frozenset((r, g) for r, g in
                         ((int(m[2]), int(m[3])) for m in map(self.LED.match, self.serial[start:]) if m))
        return self.PATTERNS.get(seen, f"unknown {sorted(seen)}")

    def log(self) -> str:
        return "\n".join(self.serial)

    def count(self, text: str) -> int:
        return sum(text in line for line in self.serial)

    def close(self):
        if self.proc.poll() is None:
            try:
                self.proc.stdin.write("quit\n")
                self.proc.stdin.flush()
                self.proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
                self.proc.wait()
        self.proc.stdin.close()
        self.proc.stdout.close()

    def kill(self):
        """Power loss: no clean shutdown."""
        self.proc.kill()
        self.proc.wait()
        self.proc.stdin.close()
        self.proc.stdout.close()




def local(hhmm: str) -> datetime:
    """A fixed day (2026-12-08) at hhmm New York time, as aware UTC."""
    h, m = map(int, hhmm.split(":"))
    return datetime(2026, 12, 8, h, m, tzinfo=TZ).astimezone(timezone.utc)


class DeviceServerTest(unittest.TestCase):
    """Starts unpaired. Most tests call pair() first."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "sim.db")
        self.nvs = os.path.join(self.tmp.name, "nvs.txt")
        self.now = local("07:00")
        self.port = 0
        self._start_server()
        self.devices = []
        self.dev = self.boot()

    def tearDown(self):
        for d in self.devices:
            d.close()
        if self.httpd:
            self._stop_server()
        self.tmp.cleanup()

    # ---- server ----

    def _start_server(self):
        self.httpd = reminder_server.make_server(
            "127.0.0.1", self.port, admin_token=ADMIN, enrollment_token=ENROLL,
            app_password=PASSWORD, db_path=self.db, clock=lambda: self.now)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def _stop_server(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.httpd.store.close()
        self.thread.join()
        self.httpd = None

    def admin(self, method, path, body=None, expect=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Authorization": f"Bearer {ADMIN}"}
        data = None
        if body is not None:
            data = json.dumps(body)
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        text = resp.read().decode()
        conn.close()
        if expect is not None:
            self.assertEqual(resp.status, expect, text)
        else:
            self.assertLess(resp.status, 300, text)
        return json.loads(text) if text else None

    def status(self) -> str:
        return self.admin("GET", "/api/status")["status"]

    def devices_on_server(self) -> dict:
        return {d["id"]: d for d in self.admin("GET", "/api/devices")["devices"]}

    def events(self, type_=None) -> list:
        evs = self.admin("GET", "/api/events")["events"]
        return [e for e in evs if type_ is None or e["type"] == type_]

    def add_reminder(self, begin="08:00", end="09:00", name="Pills") -> dict:
        return self.admin("POST", "/api/reminders",
                          {"name": name, "begin_time": begin, "end_time": end})

    def set_time(self, hhmm: str):
        self.now = local(hhmm)

    # ---- device ----

    def boot(self, enrollment=ENROLL, mac=MAC) -> Device:
        d = Device(f"http://127.0.0.1:{self.port}", self.nvs, enrollment, mac)
        self.devices.append(d)
        return d

    def reboot(self):
        """Power loss and power back on, same flash."""
        self.dev.kill()
        self.devices.remove(self.dev)
        self.dev = self.boot()

    def pair(self):
        self.dev.run(100)                       # first claim: pending
        self.admin("POST", f"/api/devices/{LIGHT_ID}/approve", {"name": "Desk light"})
        self.dev.run(CLAIM_MS + 100)            # next claim: token, then a poll
        self.assertIn("Paired: token stored", self.dev.log())
        self.assertEqual(self.dev.pattern(), "waiting", self.dev.log())

    def make_red(self):
        self.add_reminder("08:00", "09:00")
        self.set_time("08:00")
        self.dev.run(POLL_MS + 100)
        self.assertEqual(self.dev.pattern(), "firing", self.dev.log())

    # ---- tests (docs/testing.md section 3, plus edge cases) ----

    def test_boot_self_test_then_pairing_pattern(self):
        log = self.dev.log()
        self.assertLess(log.index("Self-test: red"), log.index("Self-test: green"))
        self.assertIn(f"Device id: {LIGHT_ID}", log)
        self.assertIn("No token: pairing", log)
        self.assertEqual(self.dev.pattern(3_000), "pairing", "red and green take turns")
        self.assertEqual(self.dev.count("POST /api/devices/claims -> 202"), 1)
        self.assertIn(f"Waiting for approval of {LIGHT_ID}", self.dev.log())
        self.assertEqual(self.devices_on_server()[LIGHT_ID]["status"], "pending")

    def test_claim_repeats_every_10_s_until_approved(self):
        self.dev.run(3 * CLAIM_MS + 100)
        self.assertEqual(self.dev.count("POST /api/devices/claims -> 202"), 4)
        self.assertEqual(self.dev.count("GET /api/status"), 0, "no polling before pairing")

    def test_pairing_stores_token_and_polls(self):
        self.pair()
        self.assertEqual(self.dev.count("POST /api/devices/claims -> 200"), 1)
        self.assertGreaterEqual(self.dev.count("GET /api/status -> 200"), 1)
        self.assertEqual(self.devices_on_server()[LIGHT_ID]["status"], "approved")
        self.dev.run(3 * POLL_MS)
        self.assertEqual(self.dev.count("POST /api/devices/claims"), 2, "no claims once paired")

    def test_device_id_from_mac(self):
        other = self.boot(mac="0a1b2c3d4e5f")
        self.assertIn("Device id: rl-0a1b2c3d4e5f", other.log())

    def test_red_appears_within_one_poll(self):
        self.pair()
        self.make_red()

    def test_button_turns_green_and_confirms_once(self):
        self.pair()
        self.make_red()
        self.dev.press()
        self.assertEqual(self.dev.count("Confirmation POST -> HTTP 200"), 1, self.dev.log())
        self.assertIn("Confirmed: 1", self.dev.log())

        conf = self.events("confirmation")
        self.assertEqual(len(conf), 1)
        self.assertEqual(conf[0]["device_id"], LIGHT_ID)
        self.assertEqual(self.status(), "confirmed")

        self.dev.run(3 * POLL_MS)               # later polls keep it green
        self.assertEqual(self.dev.pattern(), "confirmed")
        self.assertEqual(len(self.events("confirmation")), 1)

    def test_press_shows_confirmed_before_the_server_answers(self):
        self.pair()
        self.make_red()
        self._stop_server()                     # the request fails, so only the press shows
        start = len(self.dev.serial)
        self.dev.press()
        after = self.dev.serial[start:]
        shown = [line for line in after if line.startswith("Light -> ")]
        self.assertEqual(shown[:2], ["Light -> confirmed (blinking green)",
                                     "Light -> error (both blinking)"], "\n".join(after))

    def test_one_press_confirms_every_firing_reminder(self):
        self.pair()
        self.add_reminder("08:00", "09:00", "Pills")
        self.add_reminder("07:30", "10:00", "Water")
        self.set_time("07:30")
        self.dev.run(POLL_MS + 100)
        self.set_time("08:00")
        self.dev.run(POLL_MS + 100)
        self.assertEqual(self.dev.pattern(), "firing")
        self.dev.press()
        self.assertIn("Confirmed: 2", self.dev.log())
        self.assertEqual(len(self.events("confirmation")), 2)

    def test_button_does_nothing_unless_red(self):
        self.pair()
        self.dev.press()
        self.assertEqual(self.dev.pattern(), "waiting")
        self.assertIn("Button pressed", self.dev.log())
        self.assertEqual(self.dev.count("POST /api/confirmations"), 0)
        self.assertEqual(self.events("confirmation"), [])

    def test_button_does_nothing_while_pairing(self):
        self.dev.run(100)
        self.dev.press()
        self.assertIn("Ignored: not paired", self.dev.log())
        self.assertEqual(self.dev.count("POST /api/confirmations"), 0)

    def test_window_end_turns_off(self):
        self.pair()
        self.make_red()
        self.dev.press()
        self.set_time("09:00")
        self.dev.run(POLL_MS + 100)
        self.assertEqual(self.dev.pattern(), "waiting")

    def test_missed_reminder_turns_off(self):
        self.pair()
        self.make_red()
        self.set_time("09:00")
        self.dev.run(POLL_MS + 100)
        self.assertEqual(self.dev.pattern(), "waiting")
        self.assertEqual(len(self.events("missed")), 1)

    def test_confirmation_retried_until_server_returns(self):
        self.pair()
        self.make_red()
        polls_before = self.dev.count("GET /api/status")
        self._stop_server()
        self.dev.press()
        self.dev.run(2 * RETRY_MS + 100)        # still down: keeps retrying, shows the error
        self.assertEqual(self.dev.pattern(), "error")
        self.assertGreaterEqual(self.dev.count("Confirmation POST -> HTTP -1"), 3, self.dev.log())
        self.assertEqual(self.dev.count("GET /api/status"), polls_before, "no polling while pending")

        self._start_server()                     # same port, same database
        self.dev.run(RETRY_MS + 100)
        self.assertEqual(self.dev.count("Confirmation POST -> HTTP 200"), 1, self.dev.log())
        self.dev.run(2 * POLL_MS)
        self.assertEqual(self.dev.pattern(), "confirmed")
        self.assertEqual(len(self.events("confirmation")), 1)
        self.assertEqual(self.status(), "confirmed")

    def test_server_unreachable_shows_error_until_it_returns(self):
        self.pair()
        self.make_red()
        self._stop_server()
        self.dev.run(POLL_MS + 100)
        self.assertIn("Poll failed, HTTP -1", self.dev.log())
        self.assertEqual(self.dev.pattern(), "error")
        self._start_server()
        self.dev.run(POLL_MS + 100)
        self.assertEqual(self.dev.pattern(), "firing")

    def test_wifi_drop_and_reconnect(self):
        self.pair()
        self.dev.cmd("wifi down")
        self.assertEqual(self.dev.pattern(), "error")
        self.dev.run(30_000)
        self.assertIn("WiFi connect failed, will retry.", self.dev.log())
        self.add_reminder("08:00", "09:00")
        self.set_time("08:00")
        self.dev.cmd("wifi up")
        self.dev.run(25_000)                     # rejoin (up to 20 s) + one poll
        self.assertEqual(self.dev.pattern(), "firing", self.dev.log())

    def test_press_while_wifi_down_changes_nothing(self):
        self.pair()
        self.make_red()
        self.dev.cmd("wifi down")
        self.assertEqual(self.dev.pattern(5_000), "error", "both blink while rejoining")

        start = len(self.dev.serial)
        self.dev.cmd("trace on")
        self.dev.press(hold_ms=500)              # short press: never even read
        self.dev.cmd("button down")              # held across a rejoin attempt: read, ignored
        self.dev.run(45_000)
        self.dev.cmd("button up")
        self.dev.run(100)
        self.assertIn("Ignored: no WiFi", self.dev.log())
        shown = [(int(m[2]), int(m[3])) for m in map(Device.LED.match, self.dev.serial[start:]) if m]
        self.assertNotIn((0, 1), shown, "never green")
        self.assertEqual(self.dev.pattern(), "error")

        self.dev.cmd("wifi up")
        self.dev.run(25_000)                     # rejoin + polls
        self.assertEqual(self.dev.pattern(), "firing")
        self.assertEqual(self.dev.count("POST /api/confirmations"), 0)
        self.assertEqual(self.events("confirmation"), [])
        self.assertEqual(self.status(), "firing")

        self.dev.press()                         # online again: the button works
        self.assertEqual(self.dev.pattern(), "confirmed")
        self.assertEqual(len(self.events("confirmation")), 1)

    def test_power_loss_keeps_token_and_shows_server_state(self):
        self.pair()
        self.make_red()
        self.reboot()
        self.assertIn("Token found", self.dev.log())
        self.dev.run(100)                        # first poll right after boot
        self.assertEqual(self.dev.pattern(), "firing")
        self.dev.press()
        self.reboot()
        self.dev.run(100)
        self.assertEqual(self.dev.pattern(), "confirmed")
        self.assertEqual(self.dev.count("POST /api/devices/claims"), 0, "no new pairing")
        self.assertEqual(len(self.events("confirmation")), 1)

    def test_server_error_status_shows_error(self):
        self.pair()
        self.make_red()
        with mock.patch.object(self.httpd.store, "status", side_effect=sqlite3.Error("fault")), \
                self.assertLogs(reminder_server.log, "ERROR"):   # keeps the traceback quiet
            self.assertEqual(self.status(), "error")
            self.dev.run(POLL_MS + 100)
            self.assertIn("Server reports status error", self.dev.log())
            self.assertEqual(self.dev.pattern(), "error")
            self.dev.press()                     # last status was firing: the press counts
        self.assertEqual(len(self.events("confirmation")), 1)
        self.dev.run(POLL_MS + 100)
        self.assertEqual(self.dev.pattern(), "confirmed")

    def test_deleted_device_pairs_again(self):
        self.pair()
        self.make_red()
        claims_before = self.dev.count("POST /api/devices/claims -> 202")
        self.admin("DELETE", f"/api/devices/{LIGHT_ID}", expect=204)
        self.dev.run(POLL_MS + 100)              # 401: forget the token, claim again
        self.assertIn("Token rejected (401)", self.dev.log())
        self.assertEqual(self.dev.count("POST /api/devices/claims -> 202"), claims_before + 1,
                         self.dev.log())
        self.assertEqual(self.devices_on_server()[LIGHT_ID]["status"], "pending")
        self.admin("POST", f"/api/devices/{LIGHT_ID}/approve", {"name": "Desk light"})
        self.dev.run(CLAIM_MS + 100)
        self.assertEqual(self.dev.pattern(), "firing", self.dev.log())

    def test_erased_flash_gets_409_until_device_deleted(self):
        self.pair()
        os.remove(self.nvs)                      # flash erased: token lost
        self.reboot()
        self.dev.run(100)
        self.assertIn("Claim refused (409)", self.dev.log())
        self.admin("DELETE", f"/api/devices/{LIGHT_ID}", expect=204)
        self.dev.run(CLAIM_MS + 100)
        self.assertEqual(self.dev.count("POST /api/devices/claims -> 202"), 1)

    def test_wrong_enrollment_token(self):
        bad = self.boot(enrollment="not-the-enrollment-token", mac="0a1b2c3d4e5f")
        bad.run(CLAIM_MS + 100)
        self.assertGreaterEqual(bad.count("Claim refused, HTTP 401: check ENROLLMENT_TOKEN"), 2)
        self.assertNotIn("rl-0a1b2c3d4e5f", self.devices_on_server())


if __name__ == "__main__":
    unittest.main(verbosity=2)
