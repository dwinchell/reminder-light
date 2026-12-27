# Status

Last updated: 2026-12-11.

Terraform moved to `dwinchell/lab-infra` on 2026-12-27. Entries below about `terraform`
refer to the code as it was in `infra/aws/` here.

## Verified vs assumed

| Item | State |
|------|-------|
| Arduino IDE and Nano ESP32 board package set up | Done |
| Sketch compiles for Arduino Nano ESP32 | Verified for the api.md version (2026-12-08). The reminders API version (2026-12-09) builds for the PC simulation only; not yet compiled for the board |
| Sketch runs on hardware | Not tested (parts on order) |
| Wiring and pin assignments | Designed, not tested |
| Box fit and riser height | Calculated from published sizes, not tested |
| REST contract ([api.md](api.md)) | Implemented only by the deployed AWS server. The server code and the firmware in the repo moved to the reminders API on 2026-12-09. Until then it was implemented on both sides. Device and server tested together in simulation: the real sketch compiled for the PC with g++ 16.2 passes 11 tests against the real server (2026-12-08, Windows). Not tested with the real board |
| Server (`server/reminder_server.py`) | Moved to the reminders API 2026-12-09: 53 automated tests pass (70 with push, added the same day) (Python 3.13, Linux), and the new `server/smoke_test.sh` passes 36 checks against a local run. Not deployed yet; needs the two new SSM parameters ([deploy-aws.md](deploy-aws.md)). Previous version (api.md): built 2026-12-08; 16 automated tests pass on Python 3.10 (Windows). Running on the home LAN over plain HTTP; all checks in [testing.md](testing.md) section 2 pass against it (2026-12-08). Deployed on AWS 2026-12-08: `server/smoke_test.sh` (22 checks: every status code in [api.md](api.md), red to completion to green, duplicate completion recorded once, TLS and proxy) passes over HTTPS (2026-12-08) |
| AWS hosting ([deploy-aws.md](deploy-aws.md)) | Terraform and boot script written 2026-12-08, moved from Ubuntu 24.04 to Fedora 45 the same day. `terraform validate` and `fmt -check` pass (Terraform 1.17.2); boot script renders and passes `bash -n`; Fedora 45 arm64 AMIs confirmed in us-east-1. Applied 2026-12-08. Verified on the instance the same day: Caddy serves a valid Let's Encrypt certificate, proxies only `/api/*` (other paths 404), and redirects plain HTTP to HTTPS (308); the server reads both tokens from SSM. Not checked: dnf5-automatic updates, SELinux settings. Web app delivery (S3 bucket, GitHub OIDC deploy role, sync script, Caddy route) and `.github/workflows/deploy-web.yml` added, applied and run 2026-12-09. Server delivery moved to `.github/workflows/deploy-server.yml` the same day (user data outgrew 16 KB with push): boot script renders and passes `bash -n`, its Python scripts compile, user data is about 4 KB gzipped; `terraform validate` not run on it, not applied. Deploy hardening ([decisions/0012](decisions/0012-limit-what-a-deploy-can-run.md)) written 2026-12-11: workflow YAML parses and the boot script's Python compiles; `terraform validate` not run, not applied |
| Reminders API ([api-v2.md](api-v2.md), [openapi.yaml](openapi.yaml)) | Agreed 2026-12-08. `openapi.yaml` passes openapi-spec-validator (2026-12-09). Implemented in the server code (2026-12-09, tested, not deployed). Not implemented in the firmware. Push notifications and the `before_id` event filter were added to the contract and implemented in the server and web app 2026-12-09 (tested, not deployed) |
| Sketch against a deployed server ([testing.md](testing.md), "Against a deployed server") | `arduino/sim/test_live.py` written 2026-12-09 for the reminders API: 4 tests pass against a local server through the forwarder (Python 3.13, Linux), and against the AWS server over HTTPS (2026-12-09, reported by Dillon) |
| Web app ([web-app.md](web-app.md)) | Built 2026-12-09: unit tests pass, full walk-through in headless Chromium against the local server passes. Deployed and installed on a desktop browser 2026-12-09. Push notifications added 2026-12-09 and checked in headless Chromium (not against a real push service); not tried on the phone |

## Open items

- Replace `api.md` with the reminders API docs, now that server and firmware use it.
- Deploy the reminders server: create the enrollment token and app password in SSM, run
  `terraform apply`, then `server/smoke_test.sh`. The deployed light (if any) stops
  working until it runs the new firmware.
- Confirm the SparkFun resistor quantity (2 or 4) from the order email. The build needs 2.
- Push: create the VAPID key in SSM, `terraform apply`, run the Server workflow (see [deploy-aws.md](deploy-aws.md), "Deploying code"); try notifications on the phone.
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
