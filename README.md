# reminder-light

A small desk light that shows a reminder state, driven by a web app over REST.

| State | Light | Meaning |
|-------|-------|---------|
| off   | none  | Nothing to do |
| red   | red LED | Do the thing now |
| green | green LED | Already done |

A web app decides the state. An Arduino Nano ESP32 polls it over Wi-Fi and shows it.
Pressing the button while the light is red turns it green and reports the completion
back, so the web app can track what got done.

```
Web app / scheduler  <--HTTPS-->  Arduino Nano ESP32  --  red LED, green LED, button
   (source of truth)    polls state, reports completions
```

> **Status (2026-12-09):** the firmware compiles; nothing has been tested on hardware
> yet (parts are on order). The server is deployed on AWS with the first API; the server
> code now implements the reminders API (tested, not deployed), and the firmware is
> being moved to it.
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
| First API contract (firmware and deployed server, being replaced) | [docs/api.md](docs/api.md) |
| Reminders API contract (server done, firmware not yet) | [docs/api-v2.md](docs/api-v2.md), [docs/openapi.yaml](docs/openapi.yaml) |
| Parts list and prices | [docs/hardware/bom.md](docs/hardware/bom.md) |
| Pin wiring | [docs/hardware/wiring.md](docs/hardware/wiring.md) |
| Breadboard and box assembly | [docs/hardware/assembly.md](docs/hardware/assembly.md) |
| Firmware setup and behavior | [docs/firmware.md](docs/firmware.md) |
| Running the server, tokens, scheduling | [docs/server.md](docs/server.md) |
| Deploying the server to AWS (Terraform) | [docs/deploy-aws.md](docs/deploy-aws.md) |
| Testing and troubleshooting | [docs/testing.md](docs/testing.md) |
| What is verified, open items | [docs/status.md](docs/status.md) |
| Why things are the way they are | [docs/decisions/](docs/decisions/) |

AI assistants: start with [CLAUDE.md](CLAUDE.md).

## License

See [LICENSE](LICENSE).
