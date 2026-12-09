# REST API contract

This file is the source of truth for device and server. Change it first, then the code.

> **Being replaced.** A reminders-based contract was agreed on 2026-12-08:
> [api-v2.md](api-v2.md) and [openapi.yaml](openapi.yaml). The server code moved to it
> on 2026-12-09 (not deployed yet), and the firmware the same day. Only the deployed AWS
> server still follows this file.

Status: **implemented on both sides, tested together in simulation only.** The firmware
implements the device side (compiles, not tested on hardware). The server in `server/`
implements the server side (automated tests pass, 2026-12-08). The unchanged sketch,
compiled for the PC, passes the device-and-server tests against the real server
(2026-12-08, see [testing.md](testing.md)).

## Conventions

- Base URL: `SERVER_URL` (no trailing slash), HTTPS in practice. Every endpoint is under
  `/api/`; the firmware appends the full path (`SERVER_URL` + `/api/light`), so
  `SERVER_URL` is the bare origin, for example `https://light.example.com`. On AWS, the
  proxy forwards only `/api/*` to the server (see [deploy-aws.md](deploy-aws.md)).
- Bodies and replies are JSON, UTF-8. The device parser handles flat objects only.
- Every request sends `Authorization: Bearer <token>`.

## Tokens

| Token | Held by | Can do |
|-------|---------|--------|
| Device token | The device (`DEVICE_TOKEN` in `secrets.h`) | `GET /api/light`, `POST /api/completions` |
| Admin token | Scheduler / web app / you | Everything the device token can, plus `PUT /api/light` and `GET /api/completions` |

A leaked device token cannot change the schedule or the light. See
[decisions/0002-api-contract-and-two-tokens.md](decisions/0002-api-contract-and-two-tokens.md).

## Endpoints

### GET /api/light  (device or admin token)

Returns the state the light should show.

```json
{"state": "red", "reminder_id": "abc123"}
```

| Field | Type | Notes |
|-------|------|-------|
| `state` | string | `"off"`, `"red"` or `"green"` (required) |
| `reminder_id` | string or null | The reminder the state refers to. May be `null` or absent when `off`. |

The device treats any reply other than HTTP 200 with a valid `state` as a failed poll
and keeps its current light.

### POST /api/completions  (device or admin token)

The device reports that the user pressed the button while the light was red.

```json
{"reminder_id": "abc123", "source": "button"}
```

| Field | Notes |
|-------|-------|
| `reminder_id` | The id from the last `GET /api/light`. Sent as an empty string `""` if the server gave none. |
| `source` | Always `"button"` from the device. |

Reply: any 2xx. The device treats 2xx as success and any other code as "retry in 5 s".
The server replies `201` for a new completion and `200` for a duplicate, both with the
stored record:

```json
{"id": 7, "reminder_id": "abc123", "source": "button", "completed_at": "2026-12-08T08:03:12Z"}
```

**The server must be idempotent.** The device retries until it gets a 2xx, so the same
completion can arrive more than once (for example when the reply was lost). The server
deduplicates on `reminder_id` **per occurrence**: an occurrence starts each time
`PUT /api/light` turns the light red for a reminder (re-sending the same red reminder while
it is already red does not start a new one). So a daily `morning-meds` reminder is counted
once per day, and a late retry after the light was reset is still a duplicate.

Effect on the light: if the completion's `reminder_id` matches the reminder the light is
showing red (`""` matches a red light with no id), the server sets the state to `green`,
keeping the `reminder_id`. Otherwise the completion is recorded and the light is unchanged.

### PUT /api/light  (admin token only)

Sets the state, used by the scheduler and for testing.

```json
{"state": "red", "reminder_id": "abc123"}
```

| Field | Notes |
|-------|-------|
| `state` | `"off"`, `"red"` or `"green"` (required) |
| `reminder_id` | Optional. 1-64 characters: letters, digits, `-`, `_` (the device's JSON helper cannot handle more). Omit or `null` for none. |

Reply: `200` with the new state in the same shape as `GET /api/light`.

### GET /api/completions  (admin token only)

Lists recorded completions, newest first. Query: `limit` (1-500, default 50).

```json
{"completions": [{"id": 7, "reminder_id": "abc123", "source": "button", "completed_at": "2026-12-08T08:03:12Z"}]}
```

`completed_at` is UTC, ISO 8601. The device never calls this endpoint.

## Errors

| Code | Meaning |
|------|---------|
| 400 | Malformed body or invalid `state` |
| 401 | Missing or wrong token |
| 403 | Valid token but not allowed (device token on `PUT /api/light` or `GET /api/completions`) |
| 404 | Unknown path |
| 405 | Known path, unsupported method |
| 413 | Body over 4 KiB |

Error bodies are `{"error": "message"}`.

## Timing

| Setting | Default | Where |
|---------|---------|-------|
| Poll interval | 10 s | `POLL_INTERVAL_MS` in the sketch |
| Completion retry interval | 5 s | `RETRY_INTERVAL_MS` in the sketch |
| HTTP timeout | 8 s | `beginRequest()` in the sketch |

## Known limits of the device implementation

- The JSON helper reads flat string/number fields only. No nested objects, no escaped
  quotes inside `reminder_id`. Use simple ids (letters, digits, `-`, `_`).
- TLS certificates are not verified yet. See
  [decisions/0003-insecure-tls-for-prototype.md](decisions/0003-insecure-tls-for-prototype.md).
