# 0008: API built around reminders, devices and events

Date: 2026-12-08. Status: accepted. Server implemented 2026-12-09; firmware not yet.

## Context
The API in [../api.md](../api.md) sets light colours (`off`, `red`, `green`). It supports
one shared device token and cannot tell lights apart. More lights, a phone app and a web
app are planned, and each should decide for itself how to show a reminder. Reminders are
for things like medication, which are either done inside a time window or missed.

## Decision
Replace it with the contract in [../api-v2.md](../api-v2.md) and
[../openapi.yaml](../openapi.yaml):
- The API works on reminders with a daily local-time window (which may cross midnight),
  an `enabled` flag, and states `waiting`, `firing`, `confirmed`.
- Events `activation`, `confirmation` and `missed` record each window's outcome.
- One aggregate status (`waiting`, `firing`, `confirmed`, `error`) and one confirm-all
  call serve simple clients like the light.
- Every client is a device with its own revocable token. Lights use their ESP32 MAC as
  id and get their token by pairing, so every light runs identical firmware. Apps log in
  with the single user's password.
- The field-level contract is written in OpenAPI 3.1, so it can be validated and read
  by tools.

## Consequences
- Times are stored in local time with a time zone, so a reminder keeps its local time
  across daylight saving changes.
- A leaked or lost device can be revoked without touching the others, and each
  confirmation says which device made it.
- The server needs new tables (reminders, events, devices), a scheduler for window
  boundaries, a password and an enrollment token in its config.
- The firmware needs pairing, token storage in flash, and a new way to show state.
- `GET/PUT /api/light` and `/api/completions` are removed when the server and firmware
  move to this contract.
