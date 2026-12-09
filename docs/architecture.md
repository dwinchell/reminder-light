# Architecture

Status: firmware compiles; server passes its automated tests; nothing tested on hardware.

## Components

| Component | Role |
|-----------|------|
| Web app / server | Source of truth for reminders, devices and events. API server built (`server/`); no UI yet. |
| Scheduler | Part of the server: opens and closes reminder windows. |
| Device (light) | Arduino Nano ESP32 with a red LED, green LED and button. Pairs once, polls the aggregate status, shows it, confirms on a button press. |

```
Web app / curl --/api/reminders, /api/devices (admin or app token)--> Server
                                                                        ^
                POST /api/devices/claims (enrollment token, pairing)    |
                GET  /api/status         (light token)                  |
                POST /api/confirmations  (light token)                  |
                                                                        |
                                              Arduino Nano ESP32 (light)
```

The device sits behind a home router and cannot receive inbound calls, so it polls.
See [decisions/0001-device-is-a-client.md](decisions/0001-device-is-a-client.md).

## Light states

The server reports one aggregate status ([api-v2.md](api-v2.md), "Aggregate status").
The light shows it like this; the full list of patterns is in [firmware.md](firmware.md).

| Status | Light |
|--------|-------|
| `waiting` | none |
| `firing` | red LED |
| `confirmed` | green LED (also set by the device right after a button press) |
| `error` | unchanged |

## Light behavior

1. On first boot the light has no token. It alternates red and green and asks to be
   paired (`POST /api/devices/claims`, enrollment token) every 10 s until you approve
   it. It stores the token it gets in flash.
2. It polls `GET /api/status` every 10 s with its own token and shows the result.
3. User presses the button while red: the device turns green immediately and records a
   pending confirmation.
4. The device sends `POST /api/confirmations` with its `device_id`, which confirms every
   firing reminder. On a network error or 5xx it retries every 5 s. While a confirmation
   is pending, polling is paused so the server's older `firing` cannot overwrite the
   local green. A retry is safe: the server confirms only what is still firing.
5. A button press while the light is not red, not paired, or offline does nothing. While
   Wi-Fi is down both LEDs keep blinking so the user can see something is wrong. See
   [decisions/0007-ignore-button-while-offline.md](decisions/0007-ignore-button-while-offline.md).
6. A 401 on its token means the device was deleted: it forgets the token and goes back
   to step 1.

On boot the device runs a short red then green self-test, joins Wi-Fi (both LEDs blink
while connecting), then pairs or polls. After power loss it keeps its token and shows
whatever the server says next. Why it shows things this way:
[decisions/0009-light-display-for-reminders-api.md](decisions/0009-light-display-for-reminders-api.md).

Polling means the light can lag a server change by up to one poll interval.
