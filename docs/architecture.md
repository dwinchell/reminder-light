# Architecture

Status: firmware compiles; server passes its automated tests; nothing tested on hardware.

## Components

| Component | Role |
|-----------|------|
| Web app / server | Source of truth for reminders, devices and events. API server built (`server/`); no UI yet. |
| Scheduler | Part of the server: opens and closes reminder windows. |
| Device (light) | Arduino Nano ESP32 with one LED and a button. Pairs once, polls the aggregate status, shows it, confirms on a button press. |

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
The light shows it like this; the blink patterns are in [firmware.md](firmware.md).

| Status | Light |
|--------|-------|
| `waiting`, `confirmed` | dark |
| `firing` | reminder pattern |
| `error`, or any other error reply | server error pattern |
| No reply, or no Wi-Fi | no connection pattern |

## Light behavior

1. On first boot the light has no token. It asks to be paired (`POST /api/devices/claims`,
   enrollment token) every 10 s until you approve it, and stores the token it gets in flash.
   It shows the server error pattern until then.
2. It polls `GET /api/status` every 10 s with its own token and shows the result.
3. When you press the button while a reminder blinks, the light goes dark at once and sends
   `POST /api/confirmations` with its `device_id`, which confirms every firing reminder.
   Then it polls right away. If the confirmation did not arrive, the reminder is still
   firing on the server, so the light blinks again once it can reach the server.
4. At any other time the button does nothing.
5. A 401 on its token means the device was deleted: it forgets the token and goes back
   to step 1.

After power loss the light keeps its token and shows whatever the server says next. Why it
works this way: [decisions/0014-one-led.md](decisions/0014-one-led.md).

Polling means the light can lag a server change by up to one poll interval.
