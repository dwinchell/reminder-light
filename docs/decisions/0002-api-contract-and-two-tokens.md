# 0002: API contract and two tokens

Date: 2026-12-08. Status: accepted.

## Context
An earlier draft used `POST /red`, `POST /off`, `POST /green` and `GET /state`, polled
every 2 s, with a trigger token and a device token. It could not say which reminder was
completed, which the web app needs.

## Decision
Use `GET /api/light`, `PUT /api/light` and `POST /api/completions`, each carrying a
`reminder_id`, with a separate device token and admin token (see [../api.md](../api.md)).
The device token can only read state and report completions. Poll every 10 s.

## Consequences
- Completions are attributable to a specific reminder.
- A leaked device token cannot change the schedule.
- A slower poll saves power and server load; the cost is up to 10 s of lag.
- The old `server.py` design is dropped.
