# Status

Last updated: 2026-12-09.

## Verified vs assumed

| Item | State |
|------|-------|
| Arduino IDE and Nano ESP32 board package set up | Done |
| Sketch compiles for Arduino Nano ESP32 | Verified for the api.md version (2026-12-08). The reminders API version (2026-12-09) builds for the PC simulation only; not yet compiled for the board |
| Sketch runs on hardware | Not tested (parts on order) |
| Wiring and pin assignments | Designed, not tested |
| Box fit and riser height | Calculated from published sizes, not tested |
| REST contract ([api.md](api.md)) | Implemented only by the deployed AWS server. The server code and the firmware in the repo moved to the reminders API on 2026-12-09. Until then it was implemented on both sides. Device and server tested together in simulation: the real sketch compiled for the PC with g++ 16.2 passes 11 tests against the real server (2026-12-08, Windows). Not tested with the real board |
| Server (`server/reminder_server.py`) | Moved to the reminders API 2026-12-09: 53 automated tests pass (Python 3.13, Linux), and the new `server/smoke_test.sh` passes 36 checks against a local run. Not deployed yet; needs the two new SSM parameters ([deploy-aws.md](deploy-aws.md)). Previous version (api.md): built 2026-12-08; 16 automated tests pass on Python 3.10 (Windows). Running on the home LAN over plain HTTP; all checks in [testing.md](testing.md) section 2 pass against it (2026-12-08). Deployed on AWS 2026-12-08: `server/smoke_test.sh` (22 checks: every status code in [api.md](api.md), red to completion to green, duplicate completion recorded once, TLS and proxy) passes over HTTPS (2026-12-08) |
| AWS hosting ([deploy-aws.md](deploy-aws.md)) | Terraform and boot script written 2026-12-08, moved from Ubuntu 24.04 to Fedora 45 the same day. `terraform validate` and `fmt -check` pass (Terraform 1.17.2); boot script renders and passes `bash -n`; Fedora 45 arm64 AMIs confirmed in us-east-1. Applied 2026-12-08. Verified on the instance the same day: Caddy serves a valid Let's Encrypt certificate, proxies only `/api/*` (other paths 404), and redirects plain HTTP to HTTPS (308); the server reads both tokens from SSM. Not checked: dnf5-automatic updates, SELinux settings |
| Reminders API ([api-v2.md](api-v2.md), [openapi.yaml](openapi.yaml)) | Agreed 2026-12-08. `openapi.yaml` passes openapi-spec-validator (2026-12-09). Implemented in the server code (2026-12-09, tested, not deployed). Firmware moved to it 2026-12-09: pairing with flash token storage, `GET /api/status`, `POST /api/confirmations`. Passes 21 simulation tests against the v2 server, including the LED patterns chosen 2026-12-09 (g++ 13.3, Python 3.13, Linux, 2026-12-09). Not tested with the real board |
| Web app UI | Not built (the server is API only) |

## Open items

- Replace `api.md` with the reminders API docs, now that server and firmware use it.
- Deploy the reminders server: create the enrollment token and app password in SSM, run
  `terraform apply`, then `server/smoke_test.sh`. The deployed light (if any) stops
  working until it runs the new firmware.
- Confirm the SparkFun resistor quantity (2 or 4) from the order email. The build needs 2.
- Build a web app UI (or scheduler) on top of the server; for now use `curl` or cron.
- Compile the reminders API firmware for the board (Arduino IDE Verify).
- Point the device at the AWS server: set `SERVER_URL` (bare origin, HTTPS) and `ENROLLMENT_TOKEN`
  (from SSM, see [deploy-aws.md](deploy-aws.md)) in `secrets.h`.
- Test everything in [testing.md](testing.md) once the parts arrive.
- Check the box fit with the lid held on before drilling.
- Pin the server's CA certificate in the firmware instead of `setInsecure()` (once
  deployed, the CA is Let's Encrypt; check the served chain before choosing the root).

## Superseded

An earlier design had `server.py` with `POST /red|/off|/green`, `GET /state` polled every
2 s, and `TRIGGER_TOKEN` / `DEVICE_TOKEN`. It was replaced by the contract in
[api.md](api.md); see [decisions/0002-api-contract-and-two-tokens.md](decisions/0002-api-contract-and-two-tokens.md).
Neither `server.py` nor `firmware/light.ino` ever existed in this repo.
