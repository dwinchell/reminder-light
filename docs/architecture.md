# Architecture

Status: firmware compiles; server passes its automated tests; nothing tested on hardware.

## Components

| Component | Role |
|-----------|------|
| Web app / server | Source of truth for state and reminders. Tracks completions. API server built (`server/`); no UI yet. |
| Scheduler | Part of the web app (or cron) that sets the state when a reminder is due. |
| Device | Arduino Nano ESP32 with a red LED, green LED and button. Polls the server, shows the state, reports button presses. |

```
Scheduler / web app --PUT /api/light (admin token)--> Server (holds state)
                                                         ^
                       GET /api/light (device token)     |
                       POST /api/completions             |
                                                         |
                                       Arduino Nano ESP32 (device)
```

The device sits behind a home router and cannot receive inbound calls, so it polls.
See [decisions/0001-device-is-a-client.md](decisions/0001-device-is-a-client.md).

## States

| State | Light | Set by |
|-------|-------|--------|
| `off` | none | Server (reset / nothing due) |
| `red` | red LED | Server (a reminder is due) |
| `green` | green LED | Server, or the device locally right after a button press |

## Behavior

1. Server sets `red` with a `reminder_id`.
2. Within one poll interval (default 10 s), the device shows red.
3. User presses the button while red: the device turns green immediately and records a
   pending completion for that `reminder_id`.
4. The device POSTs the completion; on failure it retries every 5 s until the server
   returns 2xx. While a completion is pending, polling is paused so the server's older
   `red` cannot overwrite the local green.
5. The server records the completion and sets state to `green` (or `off`).
6. A button press while the light is not red does nothing.
7. A button press while Wi-Fi is down does nothing, on purpose: both LEDs keep blinking
   so the user can see something is wrong. See
   [decisions/0007-ignore-button-while-offline.md](decisions/0007-ignore-button-while-offline.md).

On boot the device runs a short red then green self-test, joins Wi-Fi (both LEDs blink
while connecting), then starts polling. After power loss it shows whatever the server
says next.

Polling means the light can lag a server change by up to one poll interval.
