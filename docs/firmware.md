# Firmware

Status: compiles for Arduino Nano ESP32 (2026-12-08, about 27% flash, 17% RAM). Not run
on hardware yet.

Location: `arduino/ReminderLight/ReminderLight.ino`. It is a REST client; it follows
[api.md](api.md).

## Setup

1. Install the Arduino IDE (2.x).
2. Boards Manager: install **Arduino ESP32 Boards** (tested with 2.0.18).
3. Select the board **Arduino Nano ESP32** and, once connected, its USB port.
4. Copy `arduino/ReminderLight/secrets.h.example` to `secrets.h` (same folder) and set:

   | Constant | Meaning |
   |----------|---------|
   | `WIFI_SSID`, `WIFI_PASS` | 2.4 GHz Wi-Fi network |
   | `SERVER_URL` | Server base URL, no trailing slash |
   | `DEVICE_TOKEN` | The device token the server expects ([api.md](api.md)) |

   `secrets.h` is gitignored. Never commit it.
5. Upload. If the computer does not see the board, try another USB cable (some are
   charge-only). If it still does not appear, double-tap the reset button to enter
   bootloader mode.

Serial monitor: 115200 baud. It logs Wi-Fi connection, the IP address, state changes,
button presses and HTTP result codes.

## Settings in the sketch

| Constant | Default | Meaning |
|----------|---------|---------|
| `POLL_INTERVAL_MS` | 10000 | How often to ask the server for the state |
| `RETRY_INTERVAL_MS` | 5000 | Retry delay for an unreported completion |
| `PIN_RED`, `PIN_GREEN`, `PIN_BUTTON` | D2, D3, D4 | See [hardware/wiring.md](hardware/wiring.md) |

## Behavior

See [architecture.md](architecture.md). Summary: poll, show state, button turns red to
green and reports the completion with retry. Both LEDs blink while Wi-Fi connects.

## Security note

HTTPS uses `setInsecure()`: the server certificate is **not verified**. Fine for a
hobby prototype; pin your server's CA with `secureClient.setCACert(...)` before relying
on it. See [decisions/0003-insecure-tls-for-prototype.md](decisions/0003-insecure-tls-for-prototype.md).
