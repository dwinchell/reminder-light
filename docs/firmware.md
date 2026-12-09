# Firmware

Status: follows the reminders API ([api-v2.md](api-v2.md), [openapi.yaml](openapi.yaml))
since 2026-12-09. Passes the simulation tests ([testing.md](testing.md)); not compiled
for the board since the move to v2, not run on hardware yet.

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
pairing, state changes, button presses and HTTP result codes.

## Pairing

The light's id is `rl-` plus its factory MAC, for example `rl-a1b2c3d4e5f6`. The serial
monitor prints it at boot (`Device id: ...`).

1. A light with no stored token shows red and green in turn and asks to be paired every
   10 s.
2. Approve it on the server with `POST /api/devices/<id>/approve` and a name (see
   [api-v2.md](api-v2.md), "Pairing a light").
3. Within 10 s the light gets its token, stores it in flash (`Preferences`, namespace
   `reminder`, key `token`) and starts showing reminders. The token survives power cuts
   and reflashing.

If the server rejects the stored token (401, for example after the device was deleted),
the light forgets it and starts pairing again. If the flash was erased after pairing, the
claim gets 409 until you delete the device on the server.

## Settings in the sketch

| Constant | Default | Meaning |
|----------|---------|---------|
| `POLL_INTERVAL_MS` | 10000 | How often to ask the server for the status |
| `RETRY_INTERVAL_MS` | 5000 | Retry delay for an unreported confirmation |
| `CLAIM_INTERVAL_MS` | 10000 | How often to repeat the pairing claim |
| `BLINK_MS` | 500 | On (and off) time of every blinking pattern |
| `PIN_RED`, `PIN_GREEN`, `PIN_BUTTON` | D2, D3, D4 | See [hardware/wiring.md](hardware/wiring.md) |

## Behavior

See [architecture.md](architecture.md). Summary: poll `GET /api/status`, show it, and on
a button press while firing show confirmed and confirm every firing reminder with retry.

Every blink is 500 ms on, 500 ms off (`BLINK_MS`).

| Light | Meaning |
|-------|---------|
| Steady green | Status `waiting`: nothing due |
| Blinking red | Status `firing`: do it now |
| Blinking green | Status `confirmed`: done |
| Both blink together | Error: no Wi-Fi, server unreachable, server reports `error`, an unexpected reply, a confirmation not yet delivered, or a pairing claim refused |
| Red and green in turn | Pairing: waiting for approval |

After the boot self-test (red, then green) the light shows the error pattern until Wi-Fi
is up. The serial log says `Light -> ...` on every change, and why on errors.

Why these choices: [decisions/0009-light-display-for-reminders-api.md](decisions/0009-light-display-for-reminders-api.md).

## Security note

HTTPS uses `setInsecure()`: the server certificate is **not verified**. Fine for a
hobby prototype; pin your server's CA with `secureClient.setCACert(...)` before relying
on it. See [decisions/0003-insecure-tls-for-prototype.md](decisions/0003-insecure-tls-for-prototype.md).
Anyone who reads the enrollment token from a light's flash can only ask to be paired;
you still approve each light.
