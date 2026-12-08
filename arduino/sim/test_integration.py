"""Integration test: the real sketch, compiled for the PC, against the real server.

ReminderLight.ino is compiled unchanged with g++ against the fake Arduino layer in this
folder (Arduino.h, WiFi.h, HTTPClient.h, sim.cpp). The test starts server/reminder_server.py
on a free local port, runs the simulated device as a child process and drives it over
stdin: advance the virtual clock, press the button, drop Wi-Fi, reboot.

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
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
SKETCH = REPO / "arduino" / "ReminderLight" / "ReminderLight.ino"
BUILD_DIR = HERE / "build"
EXE = BUILD_DIR / ("reminder_light_sim.exe" if os.name == "nt" else "reminder_light_sim")

sys.path.insert(0, str(REPO / "server"))
import reminder_server  # noqa: E402

DEVICE = "device-token-for-sim"
ADMIN = "admin-token-for-sim"

POLL_MS = 10_000   # POLL_INTERVAL_MS in the sketch
RETRY_MS = 5_000   # RETRY_INTERVAL_MS in the sketch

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

    def __init__(self, server_url: str, token: str = DEVICE):
        env = dict(os.environ, SIM_SERVER_URL=server_url, SIM_DEVICE_TOKEN=token)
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

    def press(self, hold_ms: int = 100) -> dict:
        """Press and hold the button, return the light while held, then release."""
        self.cmd("button down")
        held = self.run(hold_ms)
        self.cmd("button up")
        self.run(50)
        return held

    LED = re.compile(r"^\[led\] t=(\d+) red=(\d) green=(\d)$")

    def led_trace(self) -> list[tuple[int, int, int]]:
        """(t, red, green) for every LED change seen while "trace on" was set."""
        return [tuple(int(x) for x in m.groups())
                for m in map(self.LED.match, self.serial) if m]

    def light(self) -> str:
        s = self.status
        return {(0, 0): "off", (1, 0): "red", (0, 1): "green"}.get((s["red"], s["green"]), "both")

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


class DeviceServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "sim.db")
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
        self.httpd = reminder_server.make_server("127.0.0.1", self.port, DEVICE, ADMIN, self.db)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def _stop_server(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.httpd.store.close()
        self.thread.join()
        self.httpd = None

    def admin(self, method, path, body=None):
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
        self.assertLess(resp.status, 300, text)
        return json.loads(text)

    def set_light(self, state, reminder_id=None):
        body = {"state": state}
        if reminder_id is not None:
            body["reminder_id"] = reminder_id
        return self.admin("PUT", "/api/light", body)

    def server_light(self):
        return self.admin("GET", "/api/light")

    def completions(self):
        return self.admin("GET", "/api/completions")["completions"]

    # ---- device ----

    def boot(self, token=DEVICE) -> Device:
        d = Device(f"http://127.0.0.1:{self.port}", token)
        self.devices.append(d)
        return d

    def make_red(self, reminder_id="test1"):
        self.set_light("red", reminder_id)
        self.dev.run(POLL_MS + 100)
        self.assertEqual(self.dev.light(), "red", self.dev.log())

    # ---- tests (docs/testing.md section 3, plus edge cases) ----

    def test_boot_self_test_then_polls_off(self):
        log = self.dev.log()
        self.assertLess(log.index("State -> red"), log.index("State -> green"))
        self.assertIn("Connected. IP address:", log)
        self.dev.run(100)
        self.assertEqual(self.dev.light(), "off")
        self.assertEqual(self.dev.count("GET /api/light -> 200"), 1)

    def test_red_appears_within_one_poll(self):
        self.dev.run(100)                       # first poll: off
        self.set_light("red", "test1")
        self.dev.run(POLL_MS + 100)
        self.assertEqual(self.dev.light(), "red")

    def test_button_turns_green_and_records_one_completion(self):
        self.make_red("test1")
        held = self.dev.press()
        self.assertEqual((held["red"], held["green"]), (0, 1), "green right away")
        self.assertEqual(self.dev.count("Completion POST -> HTTP 201"), 1, self.dev.log())

        done = self.completions()
        self.assertEqual(len(done), 1)
        self.assertEqual((done[0]["reminder_id"], done[0]["source"]), ("test1", "button"))
        self.assertEqual(self.server_light(), {"state": "green", "reminder_id": "test1"})

        self.dev.run(3 * POLL_MS)               # later polls keep it green
        self.assertEqual(self.dev.light(), "green")
        self.assertEqual(len(self.completions()), 1)

    def test_button_does_nothing_unless_red(self):
        self.dev.run(100)
        self.dev.press()
        self.assertEqual(self.dev.light(), "off")
        self.assertIn("Button pressed", self.dev.log())
        self.assertEqual(self.dev.count("POST /api/completions"), 0)
        self.assertEqual(self.completions(), [])

    def test_red_without_reminder_id(self):
        self.set_light("red")
        self.dev.run(POLL_MS + 100)
        self.assertEqual(self.dev.light(), "red")
        self.dev.press()
        self.assertEqual([c["reminder_id"] for c in self.completions()], [""])
        self.assertEqual(self.server_light()["state"], "green")

    def test_reset_to_off(self):
        self.make_red()
        self.set_light("off")
        self.dev.run(POLL_MS + 100)
        self.assertEqual(self.dev.light(), "off")

    def test_completion_retried_until_server_returns(self):
        self.make_red("test1")
        polls_before = self.dev.count("GET /api/light")
        self._stop_server()
        self.dev.press()
        self.assertEqual(self.dev.light(), "green")
        self.dev.run(2 * RETRY_MS + 100)        # still down: keeps retrying, stays green
        self.assertEqual(self.dev.light(), "green")
        self.assertGreaterEqual(self.dev.count("Completion POST -> HTTP -1"), 3, self.dev.log())
        self.assertEqual(self.dev.count("GET /api/light"), polls_before, "no polling while pending")

        self._start_server()                     # same port, same database
        self.dev.run(RETRY_MS + 100)
        self.assertEqual(self.dev.count("Completion POST -> HTTP 201"), 1, self.dev.log())
        self.dev.run(2 * POLL_MS)
        self.assertEqual(self.dev.light(), "green")
        self.assertEqual(len(self.completions()), 1)
        self.assertEqual(self.server_light()["state"], "green")

    def test_wifi_drop_and_reconnect(self):
        self.dev.run(100)
        self.dev.cmd("wifi down")
        self.dev.run(30_000)
        self.assertIn("WiFi connect failed, will retry.", self.dev.log())
        self.set_light("red", "test1")
        self.dev.cmd("wifi up")
        self.dev.run(25_000)                     # rejoin (up to 20 s) + one poll
        self.assertEqual(self.dev.light(), "red", self.dev.log())

    def test_press_while_wifi_down_changes_nothing(self):
        self.make_red("test1")
        self.dev.cmd("trace on")
        self.dev.cmd("wifi down")
        self.dev.run(5_000)
        # Both LEDs blink together while the device tries to rejoin.
        blink = [(r, g) for _, r, g in self.dev.led_trace()]
        self.assertIn((1, 1), blink)
        self.assertIn((0, 0), blink)
        self.assertGreaterEqual(blink.count((1, 1)), 5)

        self.dev.press(hold_ms=500)              # short press: never even read
        self.dev.cmd("button down")              # held across a rejoin attempt: read, ignored
        self.dev.run(45_000)
        self.dev.cmd("button up")
        self.dev.run(100)
        self.assertIn("Ignored: no WiFi", self.dev.log())
        self.assertEqual(self.dev.light(), "red")
        self.assertNotIn((0, 1), [(r, g) for _, r, g in self.dev.led_trace()], "never green")

        self.dev.cmd("wifi up")
        self.dev.run(25_000)                     # rejoin + polls
        self.assertEqual(self.dev.light(), "red")
        self.assertEqual(self.dev.count("POST /api/completions"), 0)
        self.assertEqual(self.completions(), [])
        self.assertEqual(self.server_light()["state"], "red")

        self.dev.press()                         # online again: the button works
        self.assertEqual(self.dev.light(), "green")
        self.assertEqual(len(self.completions()), 1)

    def test_power_loss_shows_server_state(self):
        self.make_red("test1")
        self.dev.kill()
        self.devices.remove(self.dev)
        self.dev = self.boot()
        self.dev.run(100)                        # first poll right after boot
        self.assertEqual(self.dev.light(), "red")
        self.dev.press()
        self.dev.kill()
        self.devices.remove(self.dev)
        self.dev = self.boot()
        self.dev.run(100)
        self.assertEqual(self.dev.light(), "green")
        self.assertEqual(len(self.completions()), 1)

    def test_wrong_token_keeps_light_and_logs_401(self):
        self.set_light("red", "test1")
        bad = self.boot(token="not-the-device-token")
        bad.run(POLL_MS + 100)
        self.assertEqual(bad.light(), "off")
        self.assertGreaterEqual(bad.count("Poll failed, HTTP 401"), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
