# Status

Last updated: 2026-12-08.

## Verified vs assumed

| Item | State |
|------|-------|
| Arduino IDE and Nano ESP32 board package set up | Done |
| Sketch compiles for Arduino Nano ESP32 | Verified |
| Sketch runs on hardware | Not tested (parts on order) |
| Wiring and pin assignments | Designed, not tested |
| Box fit and riser height | Calculated from published sizes, not tested |
| REST contract ([api.md](api.md)) | Implemented on both sides. Device and server tested together in simulation: the real sketch compiled for the PC with g++ 16.2 passes 11 tests against the real server (2026-12-08, Windows). Not tested with the real board |
| Server (`server/reminder_server.py`) | Built 2026-12-08; 16 automated tests pass on Python 3.10 (Windows). Running on the home LAN over plain HTTP; all checks in [testing.md](testing.md) section 2 pass against it (2026-12-08). Not on the internet, no HTTPS |
| AWS hosting ([deploy-aws.md](deploy-aws.md)) | Terraform and boot script written 2026-12-08, moved from Ubuntu 24.04 to Fedora 45 the same day. `terraform validate` and `fmt -check` pass (Terraform 1.17.2); boot script renders and passes `bash -n`; Fedora 45 arm64 AMIs confirmed in us-east-1. Caddy proxies only `/api/*` (added 2026-12-08; Caddyfile not run). Never applied, so the packages, dnf5-automatic, SELinux settings and the SSM agent install are unchecked on an instance |
| Web app UI | Not built (the server is API only) |

## Open items

- Confirm the SparkFun resistor quantity (2 or 4) from the order email. The build needs 2.
- Build a web app UI (or scheduler) on top of the server; for now use `curl` or cron.
- Deploy the server to AWS: follow
  [deploy-aws.md](deploy-aws.md) (hosting chosen 2026-12-08, see
  [decisions/0006-host-on-ec2-with-terraform.md](decisions/0006-host-on-ec2-with-terraform.md)).
- Test everything in [testing.md](testing.md) once the parts arrive.
- Check the box fit with the lid held on before drilling.
- Pin the server's CA certificate in the firmware instead of `setInsecure()` (once
  deployed, the CA is Let's Encrypt; check the served chain before choosing the root).

## Superseded

An earlier design had `server.py` with `POST /red|/off|/green`, `GET /state` polled every
2 s, and `TRIGGER_TOKEN` / `DEVICE_TOKEN`. It was replaced by the contract in
[api.md](api.md); see [decisions/0002-api-contract-and-two-tokens.md](decisions/0002-api-contract-and-two-tokens.md).
Neither `server.py` nor `firmware/light.ino` ever existed in this repo.
