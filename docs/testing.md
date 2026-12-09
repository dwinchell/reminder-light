# Testing and troubleshooting

Status: section 2 passes against the reminders API ([api-v2.md](api-v2.md)): automated
tests and `server/smoke_test.sh` against a local server, 2026-12-09. Sections 1 and 3 and
the simulation describe the firmware on [api.md](api.md); the simulation passed against
the previous server (2026-12-08) and needs the firmware moved to the reminders API before
it passes again. None of it has run on hardware yet.
Update [status.md](status.md) as checks pass.

In the commands below, set `SERVER` and `ADMIN_TOKEN` in your shell first.

## 1. Device alone (no server)

1. Upload the sketch with real Wi-Fi settings. Open the serial monitor at 115200 baud.
2. On boot the red LED then the green LED flash once, then both blink while Wi-Fi
   connects.
3. Serial shows `Connected. IP address: ...`. With no server running, you will see
   `Poll failed, HTTP -1` every 10 s. That is expected.
4. Wiring check: the LEDs flashing at boot proves both LED circuits. Pressing the button
   prints `Button pressed`.

## 2. Server alone

The automated tests (`cd server && python -m unittest -v`) cover the checks below and
pass (2026-12-09). To repeat them against a deployed server, run `server/smoke_test.sh`.
It checks TLS, the HTTP redirect, the main error codes, app login, pairing a test light,
and a reminder that fires and is confirmed, then deletes what it created (the reminder's
events stay). The firing check waits for the next minute, so a run takes about 1 to 2
minutes. It reads `ADMIN_TOKEN`, `ENROLLMENT_TOKEN` and `APP_PASSWORD`, or SSM if those
are unset, and refuses to run unless the status is `waiting`, because confirming
confirms every firing reminder. It passes 36 checks against a local server (2026-12-09);
not yet run against AWS.

```bash
SERVER=https://light.example.com bash server/smoke_test.sh
```

Or by hand with `curl`:

```bash
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" "$SERVER/api/status"
# expect: {"status":"waiting"} (or firing / confirmed)
```

| Check | Expect |
|-------|--------|
| Request with no token or the wrong token | 401 |
| A light or enrollment token on an endpoint it may not use | 403 |
| `POST /api/confirmations` twice | 200 both times, the second with `{"confirmed":0}` |

## 3. Device and server together

1. **Red.** Set the state to red. Within about 10 s the red LED comes on.
2. **Button.** Press the button while red. The light turns green right away, and the
   server records one completion for that `reminder_id`.
3. **Reset.** Set the state to `off`. The light goes dark within about 10 s.
4. **Offline completion.** With the light red, stop the server (or cut Wi-Fi), press the
   button, then restore it. The light stays green, and the completion arrives within
   about 5 s of the server coming back, once.
5. **Power loss.** Unplug and replug the board. It rejoins Wi-Fi and shows the server's
   current state.

## Simulated device (no hardware)

`arduino/sim/` runs the real, unchanged `ReminderLight.ino` on the PC against the real
server. The test compiles the sketch with g++ against a small fake Arduino layer, starts
`server/reminder_server.py` on a free local port with a temporary database, then drives the
simulated board: it advances a virtual clock, presses the button, drops Wi-Fi, stops the
server and reboots the board.

Needs g++ (any C++17 g++; on Windows, for example
`winget install BrechtSanders.WinLibs.POSIX.UCRT`). Run from the repo root:

```bash
python -m unittest discover -s arduino/sim -v
```

The tests skip if g++ is not on `PATH`; set `CXX` to point at a compiler elsewhere. The build
goes to `arduino/sim/build/` (gitignored) and uses `arduino/sim/sim_secrets.h`, never your
real `secrets.h`.

| Fake | Behaves like |
|------|--------------|
| `millis()`, `delay()` | Virtual clock: a 10 s poll takes no real time |
| LED pins | Recorded; the test reads red and green |
| Button pin | Held or released by the test (active LOW, like `INPUT_PULLUP`) |
| `WiFi` | Joins after 300 ms virtual time; the test can take it down |
| `HTTPClient` | Real HTTP/1.1 over TCP to the server, ESP32 error codes (`-1` and so on) |
| `Serial` | Printed to stdout; the test checks the log lines |

Covered: every check in section 3 (red, button, reset, offline completion, power loss),
plus a button press when not red, red with no `reminder_id`, a Wi-Fi drop and a wrong
token.

Not covered: the ESP32's own Wi-Fi, TLS and HTTPClient code, `https://` URLs (the fake
fails them with `-1`), real timing, the wiring and the LEDs themselves. Those still need
the hardware checks above. Why simulate this way:
[decisions/0005-simulate-device-on-pc.md](decisions/0005-simulate-device-on-pc.md).

While Wi-Fi is down, both LEDs blink together (250 ms on, 250 ms off) and a button press
changes nothing (see [architecture.md](architecture.md)). The simulation checks this,
including a press held across a rejoin attempt, which the firmware used to accept
before 2026-12-08.

## Troubleshooting

| Symptom | Likely cause |
|---------|--------------|
| Computer does not see the board | Charge-only USB cable; try another. Or double-tap reset |
| No LED lights | LED backwards, missing resistor, or wrong breadboard row |
| Both LEDs blink forever | Wi-Fi name or password wrong, or a 5 GHz-only network |
| Light never changes | Wrong `SERVER_URL`, token mismatch, or server unreachable (check serial for `Poll failed, HTTP ...`) |
| `Poll failed, HTTP 401` | Wrong or missing `DEVICE_TOKEN` |
| `Unexpected reply: ...` | Server reply is not the shape in [api.md](api.md) |
| Button does nothing | It only acts while the light is red and Wi-Fi is up (both LEDs blinking means no Wi-Fi); check the D4 and GND wiring |
| Light lags a server change | Normal; the device polls every 10 s |
| Works on the bench, not in the box | Box too shallow or a wire pulled out; check riser height and re-seat the Nano |
