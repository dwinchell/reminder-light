# Testing and troubleshooting

Status: section 2 passes against the reminders API ([api-v2.md](api-v2.md)): automated
tests and `server/smoke_test.sh` against a local server, 2026-12-09. Section 3 passes in
simulation against the reminders API (see "Simulated device", 2026-12-09). None of it has
run on hardware yet.
Update [status.md](status.md) as checks pass.

In the commands below, set `SERVER` and `ADMIN_TOKEN` in your shell first.

## 1. Device alone (no server)

1. Upload the sketch with real Wi-Fi settings. Open the serial monitor at 115200 baud.
2. On boot the red LED then the green LED flash once, then both blink until Wi-Fi
   connects.
3. Serial shows `Device id: rl-...` and `Connected. IP address: ...`. With no token
   stored, red and green take turns. With no server running, both blink. With no server running, you will see
   `Claim failed, HTTP -1` every 10 s. That is expected.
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

1. **Pair.** Boot a light with no token. It alternates red and green and appears as
   `pending` in `GET /api/devices`. Approve it. Within about 10 s it turns steady green
   (or shows the current status).
2. **Red.** Make a reminder fire (its window opens while it is enabled). Within about
   10 s the red LED starts blinking.
3. **Button.** Press the button while red blinks. Green starts blinking right away, and the
   server records one `confirmation` event per firing reminder, with the light's
   `device_id`.
4. **Window end.** When the window ends, the light turns steady green within about 10 s, whether
   or not it was confirmed (a missed one also records a `missed` event).
5. **Offline confirmation.** With the light red, stop the server, press the button, then
   restore it. Green blinks, then both blink while the server is down. The confirmation
   arrives within about 5 s of the server coming back, once, and green blinks again.
6. **Power loss.** Unplug and replug the board. It rejoins Wi-Fi, keeps its token (no
   pairing pattern) and shows the server's current status.
7. **Revoke.** Delete the device on the server. Within about 10 s the light starts the
   pairing pattern again.

## Simulated device (no hardware)

`arduino/sim/` runs the real, unchanged `ReminderLight.ino` on the PC against the real
server. The test compiles the sketch with g++ against a small fake Arduino layer, starts
`server/reminder_server.py` on a free local port with a temporary database and a fake
clock, then drives the simulated board: it advances a virtual clock, opens and closes
reminder windows, approves and deletes the light, presses the button, drops Wi-Fi, stops
the server and reboots the board.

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
| `Preferences` | A file in the test's temporary folder, so the token survives a reboot |
| `ESP.getEfuseMac()` | Returns the MAC the test sets (`SIM_MAC`, default `a1b2c3d4e5f6`) |

Covered: every check in section 3, plus each LED pattern, an unreachable server, the claim repeating every 10 s, the device id
from the MAC, one press confirming two firing reminders, a button press when not red or
not paired, a server `error` status, a Wi-Fi drop, a flash erased after pairing (409)
and a wrong enrollment token.

Not covered: the ESP32's own Wi-Fi, TLS and HTTPClient code, `https://` URLs (the fake
fails them with `-1`), real timing, the wiring and the LEDs themselves. Those still need
the hardware checks above. Why simulate this way:
[decisions/0005-simulate-device-on-pc.md](decisions/0005-simulate-device-on-pc.md).

While Wi-Fi is down, both LEDs blink together (500 ms on, 500 ms off) and a button press
changes nothing (see [architecture.md](architecture.md)). The simulation checks this,
including a press held across a rejoin attempt, which the firmware used to accept
before 2026-12-08.

### Against a deployed server

`arduino/sim/test_live.py` runs the same simulated board against a deployed server
instead of a local one. It is skipped unless `SIM_LIVE_SERVER` is set to the server's bare
origin:

```bash
SIM_LIVE_SERVER=https://light.example.com python -m unittest discover -s arduino/sim -v
```

The fake `HTTPClient` has no TLS, so the test starts a plain-HTTP forwarder on `127.0.0.1`
for the simulated board; the forwarder makes the real HTTPS request (certificate verified)
to the server. Stopping the forwarder stands in for the server going down. The admin and
enrollment tokens come from `ADMIN_TOKEN` and `ENROLLMENT_TOKEN`, or from SSM if those are
unset (as for `server/smoke_test.sh`).

The server runs on real time, so this is a short set of 4 tests, and one waits for the next
minute boundary (about 1.5 minutes in all):

| Test | Checks |
|------|--------|
| Pairing | Claim, approve, token delivered, polls show steady green |
| Fire and offline press | A 2-minute UTC reminder fires; the press while the server is unreachable is retried and delivered once, with the light's `device_id` |
| Revoke | Deleting the light makes it claim again |
| Wrong enrollment token | Claims get 401; no device is created |

Like `server/smoke_test.sh`, it refuses to run unless the status is `waiting`, because a press
confirms every firing reminder (`SIM_LIVE_FORCE=1` overrides). It uses the test light
`rl-00000000000a` and a reminder named `sim-live-<epoch>`, and deletes both at the end. The
reminder's activation and confirmation events stay in the event log.

It does not run the firmware's own `https` branch (`WiFiClientSecure`), since the board's side
of the forwarder is plain HTTP.

## Troubleshooting

| Symptom | Likely cause |
|---------|--------------|
| Computer does not see the board | Charge-only USB cable; try another. Or double-tap reset |
| No LED lights | LED backwards, missing resistor, or wrong breadboard row |
| Both LEDs blink forever | An error: check serial. Often Wi-Fi name or password wrong, a 5 GHz-only network, a wrong `SERVER_URL` or `ENROLLMENT_TOKEN`, or the server is down |
| Red and green take turns forever | Not paired: approve the light's id on the server (serial shows `Waiting for approval of rl-...`) |
| `Claim refused, HTTP 401: check ENROLLMENT_TOKEN` | `ENROLLMENT_TOKEN` in `secrets.h` does not match the server |
| `Claim refused (409)` | The light lost its token (flash erased). Delete the device on the server |
| `Server reports status error` | Server fault; check the server log. Both LEDs blink |
| `Unexpected reply: ...` | Server reply is not the shape in [openapi.yaml](openapi.yaml) |
| Button does nothing | It only acts after the server last said firing, while paired and with Wi-Fi up; check the D4 and GND wiring |
| Light lags a server change | Normal; the device polls every 10 s |
| Works on the bench, not in the box | Box too shallow or a wire pulled out; check riser height and re-seat the Nano |
