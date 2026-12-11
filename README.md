# reminder-light

A small desk light that shows a reminder state, driven by a web app over REST.

| Status | Light | Meaning |
|--------|-------|---------|
| waiting | steady green | Nothing to do |
| firing | blinking red | Do the thing now |
| confirmed | blinking green | Already done |

Both LEDs blinking means an error; red and green in turn means pairing. Details:
[docs/firmware.md](docs/firmware.md).

A web app decides the state. An Arduino Nano ESP32 polls it over Wi-Fi and shows it.
Pressing the button while red blinks confirms the reminder,
so the web app can track what got done.

```
Web app / scheduler  <--HTTPS-->  Arduino Nano ESP32  --  red LED, green LED, button
   (source of truth)    polls status, confirms reminders
```

> **Status (2026-12-09):** nothing has been tested on hardware
> yet (parts are on order). The server is deployed on AWS with the first API; the server
> code and the firmware now use the reminders API (tested in simulation, not deployed;
> the new firmware is not yet compiled for the board).
> See [docs/status.md](docs/status.md).

## Quickstart (firmware)

1. Install the Arduino IDE, then **Arduino ESP32 Boards** in Boards Manager.
2. Open `arduino/ReminderLight/ReminderLight.ino`, select **Arduino Nano ESP32**.
3. Copy `arduino/ReminderLight/secrets.h.example` to `secrets.h` and fill it in.
4. Upload. Details: [docs/firmware.md](docs/firmware.md).

## Quickstart (server)

Python 3.10+, no dependencies. See [docs/server.md](docs/server.md).

```bash
cd server
ADMIN_TOKEN=... ENROLLMENT_TOKEN=... APP_PASSWORD=... python reminder_server.py
```

## Documentation

| Topic | File |
|-------|------|
| How the pieces fit, state machine | [docs/architecture.md](docs/architecture.md) |
| First API contract (deployed server only, being replaced) | [docs/api.md](docs/api.md) |
| Reminders API contract (server and firmware) | [docs/api-v2.md](docs/api-v2.md), [docs/openapi.yaml](docs/openapi.yaml) |
| Parts list and prices | [docs/hardware/bom.md](docs/hardware/bom.md) |
| Pin wiring | [docs/hardware/wiring.md](docs/hardware/wiring.md) |
| Breadboard and box assembly | [docs/hardware/assembly.md](docs/hardware/assembly.md) |
| Firmware setup and behavior | [docs/firmware.md](docs/firmware.md) |
| Running the server, tokens, scheduling | [docs/server.md](docs/server.md) |
| Phone web app (PWA): screens, running it locally | [docs/web-app.md](docs/web-app.md) |
| Deploying the server to AWS (Terraform) | [docs/deploy-aws.md](docs/deploy-aws.md) |
| Testing and troubleshooting | [docs/testing.md](docs/testing.md) |
| What is verified, open items | [docs/status.md](docs/status.md) |
| Why things are the way they are | [docs/decisions/](docs/decisions/) |

## How this was built

This project is co-developed with [Claude](https://claude.ai) (Anthropic's
AI model) through Claude Code. Commits Claude wrote carry a
`Co-authored-by: Claude ...` trailer, and pull requests it opened say so in
the description. I review and merge every change. AI assistants working
here should start with [CLAUDE.md](CLAUDE.md).

## License

See [LICENSE](LICENSE).
