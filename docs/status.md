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
| REST contract ([api.md](api.md)) | Implemented on both sides; device and server not yet tested together |
| Server (`server/reminder_server.py`) | Built 2026-12-08; 16 automated tests pass on Python 3.10 (Windows). Running on the home LAN over plain HTTP; all checks in [testing.md](testing.md) section 2 pass against it (2026-12-08). Not on the internet, no HTTPS |
| Web app UI | Not built (the server is API only) |

## Open items

- Confirm the SparkFun resistor quantity (2 or 4) from the order email. The build needs 2.
- Build a web app UI (or scheduler) on top of the server; for now use `curl` or cron.
- Choose hosting and HTTPS for the server.
- Test everything in [testing.md](testing.md) once the parts arrive.
- Check the box fit with the lid held on before drilling.
- Pin the server's CA certificate in the firmware instead of `setInsecure()`.

## Superseded

An earlier design had `server.py` with `POST /red|/off|/green`, `GET /state` polled every
2 s, and `TRIGGER_TOKEN` / `DEVICE_TOKEN`. It was replaced by the contract in
[api.md](api.md); see [decisions/0002-api-contract-and-two-tokens.md](decisions/0002-api-contract-and-two-tokens.md).
Neither `server.py` nor `firmware/light.ino` ever existed in this repo.
