# Firmware

Status: follows the reminders API ([api-v2.md](api-v2.md), [openapi.yaml](openapi.yaml))
since 2026-12-09, one LED since 2026-12-27. Compiles for the Nano ESP32 (board package
2.0.18) and passes the simulation tests ([testing.md](testing.md)); not run on hardware yet.

Location: `arduino/ReminderLight/ReminderLight.ino`. It is a REST client.

## Setup

1. Install the Arduino IDE (2.x).
2. Boards Manager: install **Arduino ESP32 Boards** (tested with 2.0.18).
3. Select the board **Arduino Nano ESP32** and, once connected, its USB port.
4. Copy `arduino/ReminderLight/secrets.h.example` to `secrets.h` (same folder) and set:

   | Constant | Meaning |
   |----------|---------|
   | `WIFI_SSID`, `WIFI_PASS` | 2.4 GHz Wi-Fi network |
   | `SERVER_URL` | Server base URL, no trailing slash |
   | `ENROLLMENT_TOKEN` | The server's enrollment token, the same for every light ([api-v2.md](api-v2.md), "Tokens") |

   `secrets.h` is gitignored. Never commit it. It holds nothing specific to one light,
   so every light runs the same build. A `secrets.h` from before 2026-12-09 has
   `DEVICE_TOKEN` instead of `ENROLLMENT_TOKEN` and no longer compiles.
5. Upload. If the computer does not see the board, try another USB cable (some are
   charge-only). If it still does not appear, double-tap the reset button to enter
   bootloader mode.
6. Pair the light (below).

Serial monitor: 115200 baud. It logs the device id, Wi-Fi connection, the IP address,
pairing, and the path and HTTP result code of every request.

## Pairing

The light's id is `rl-` plus its factory MAC, for example `rl-a1b2c3d4e5f6`. The serial
monitor prints it at boot (`Device id: ...`).

1. A light with no stored token shows the server error pattern and asks to be paired every
   10 s.
2. Approve it on the web app's Devices page, or with `POST /api/devices/<id>/approve` and a
   name (see [api-v2.md](api-v2.md), "Pairing a light").
3. Within 10 s the light gets its token, stores it in flash (`Preferences`, namespace
   `reminder`, key `token`) and starts showing reminders. The token survives power cuts
   and reflashing.

If the server rejects the stored token (401, for example after the device was deleted),
the light forgets it and starts pairing again. If the flash was erased after pairing, the
claim gets 409 until you delete the device on the server.

## Settings in the sketch

| Constant | Default | Meaning |
|----------|---------|---------|
| `CHECK_INTERVAL_MS` | 10000 | How often to ask the server (status, or pairing) |
| `FIRING`, `NO_CONNECTION`, `SERVER_ERROR` | below | Blink patterns, one character per 100 ms |
| `PIN_LED`, `PIN_BUTTON` | D2, D4 | See [hardware/wiring.md](hardware/wiring.md) |

## Behavior

Poll `GET /api/status`, show it, and on a button press while a reminder blinks confirm every
firing reminder. More in [architecture.md](architecture.md).

| Light | Pattern (`#` is on, 2 s) | Meaning |
|-------|--------------------------|---------|
| Dark | `....................` | Nothing to do: status `waiting` or `confirmed` |
| Blinking evenly | `#####.....#####.....` | Status `firing`: do it now |
| One short flash | `#...................` | No connection: no Wi-Fi, or no reply from the server |
| Three quick flashes | `#..#..#.............` | The server replied with an error, status `error` or something unexpected, or the light is not paired |

The LED is on for one second at power-up, then shows no connection until the first reply.
An error hides a firing reminder until the next good reply, at most 10 s after the fault ends.
The serial log says which request failed.

A timer drives the LED and reads the button, so both keep working while the sketch waits
for Wi-Fi or the server.

Why these choices: [decisions/0014-one-led.md](decisions/0014-one-led.md).

## Security note

HTTPS uses `setInsecure()`: the server certificate is **not verified**. Fine for a
hobby prototype; pin your server's CA with `secureClient.setCACert(...)` before relying
on it. See [decisions/0003-insecure-tls-for-prototype.md](decisions/0003-insecure-tls-for-prototype.md).
Anyone who reads the enrollment token from a light's flash can only ask to be paired;
you still approve each light.
