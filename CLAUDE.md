# CLAUDE.md

Desk reminder light: an Arduino Nano ESP32 shows the reminders' aggregate status
(steady green / blinking red / blinking green) fetched from a web app over REST, and confirms reminders with a button.

## Read first
- `docs/api-v2.md` and `docs/openapi.yaml` are the **contract** between device and
  server (reminders, devices, events). Read both before changing firmware or server
  code. Change the contract there first, then the code.
- `docs/api.md` is the first contract. Only the deployed AWS server still follows it,
  until the reminders server is deployed; then replace it.
- `docs/status.md` says what is verified vs assumed. Update it when that changes.

## Repo map
- `arduino/ReminderLight/ReminderLight.ino` - firmware (REST client)
- `arduino/ReminderLight/secrets.h.example` - template for the gitignored `secrets.h`
- `server/reminder_server.py` - REST server for the reminders API (Python 3.10+, stdlib only, SQLite)
- `server/test_reminder_server.py`, `server/test_push.py` - server tests: `cd server && python -m unittest -v` (push tests need `openssl`)
- `server/smoke_test.sh` - smoke test of a deployed server: `SERVER=https://<host> bash server/smoke_test.sh` (see `docs/testing.md`)
- `arduino/sim/` - fake Arduino layer; runs the real sketch on the PC against the real
  server: `python -m unittest discover -s arduino/sim -v` (needs g++). See `docs/testing.md`
- `web/` - phone web app (PWA, vanilla JS, no build): `cd web && node --test`. See `docs/web-app.md`
- `infra/aws/` - Terraform for hosting the server on EC2 (see `docs/deploy-aws.md`); `*.tfvars` and state are gitignored
- `.github/workflows/` - deploy the server and the web app from `main` (S3 + SSM); Terraform does not ship code
- `docs/` - all documentation (see README for the index)

## Hard rules
- Attribution: end every commit message with a blank line and
  `Co-authored-by: Claude <model name> <noreply@anthropic.com>`, and end every
  pull request description with
  `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
  Never rewrite or remove these lines from existing commits.
- NEVER commit `secrets.h` or any real token, Wi-Fi password or server URL.
  `secrets.h` is gitignored; edit `secrets.h.example` for template changes.
- The device is an HTTP **client**. It does not run a server (it sits behind a home
  router). See `docs/decisions/0001-device-is-a-client.md`.
- Pins are defined once, in `ReminderLight.ino` (`PIN_RED`, `PIN_GREEN`, `PIN_BUTTON`)
  and documented once, in `docs/hardware/wiring.md`. Keep them in sync.
- Each fact lives in one doc. Link to it; do not copy it. Prices live only in
  `docs/hardware/bom.md`.
- Firmware uses `setInsecure()` for HTTPS (prototype only, no certificate check).
  Do not present it as secure. See `docs/decisions/0003-insecure-tls-for-prototype.md`.

## Firmware: build and verify
- Board: **Arduino Nano ESP32** (core: Arduino ESP32 Boards 2.0.x). Sketch folder name
  must equal the `.ino` name.
- Compile check: Arduino IDE Verify, or `arduino-cli compile --fqbn arduino:esp32:nano_nora arduino/ReminderLight`
  (needs a local `secrets.h`; copy the example if absent).
- Serial monitor: 115200 baud.
- The JSON parser in the sketch is a tiny helper for flat replies. If the contract
  gains nested fields, switch to ArduinoJson rather than extending it.

## Conventions
- Markdown: plain, no escaped underscores or asterisks, fenced code with a language tag,
  tables for specs. Commands must be copy-pasteable.
- Doc files cover one topic each and carry a "Status" line (compiled / tested on hardware).
- Record non-obvious choices as a short file in `docs/decisions/`.
- Dates are absolute (`2026-12-08`), never "today" or "recently".
