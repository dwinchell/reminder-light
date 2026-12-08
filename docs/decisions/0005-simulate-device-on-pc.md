# 0005: Integration-test the firmware by compiling it for the PC

Date: 2026-12-08. Status: accepted.

## Context
The parts are not here yet, and even with them an end-to-end check by hand is slow. We
want an automated test that runs the real firmware logic (polling, debounce, retry, the
JSON helper) against the real server.

## Decision
Compile the unchanged `ReminderLight.ino` with g++ against a small fake Arduino layer in
`arduino/sim/` (virtual clock, recorded pins, switchable Wi-Fi, an HTTPClient that makes
real HTTP requests). A Python test runs it as a child process against
`server/reminder_server.py` and drives it over stdin.

We did not pick a full chip emulator (Wokwi). It runs the real ESP32 binary, but it needs an
account, it can only reach a local server through a gateway, and it is slower and harder
to script.

## Consequences
- Fast and repeatable (about 15 s), no hardware, no accounts. It can run in CI.
- The sketch must stay buildable against the fake layer. If it starts using a new
  Arduino API, add it to `arduino/sim/`.
- It does not test the ESP32 Wi-Fi, TLS or HTTPClient code, or the wiring. Hardware
  checks in `docs/testing.md` are still needed.
