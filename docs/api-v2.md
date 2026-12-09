# Reminders API (v2) behaviour

Status: **agreed 2026-12-08. Implemented by the server code on 2026-12-09** (automated
tests, not deployed; see [server.md](server.md)). The firmware and the deployed server
still implement [api.md](api.md). This contract replaces it when they are updated.
Push notifications and the `before_id` event filter were added and implemented on
2026-12-09 (server and web app; see [web-app.md](web-app.md) for what was tried).

The API works on reminders, not light colours. Each client (a light, a phone, a browser)
decides how to show the state.

- [openapi.yaml](openapi.yaml) defines every endpoint, field and status code.
- This file defines the behaviour a schema cannot express. Read both.

Why: [decisions/0008-reminders-api.md](decisions/0008-reminders-api.md).

## Conventions

- Base URL, `/api/` prefix, JSON bodies, 4 KiB body limit and the `{"error": "..."}`
  error body are unchanged from [api.md](api.md).
- Every call sends `Authorization: Bearer <token>`, except `POST /api/sessions`
  (login), where the password is the credential.
- Replies that a light reads (`/api/status`, `/api/confirmations`, `/api/devices/claims`)
  are flat JSON, so the firmware's small parser can read them.
- Timestamps are UTC, ISO 8601. Times of day are local `HH:MM` in the reminder's
  `timezone` (IANA name, default `America/New_York`), so a reminder keeps its local
  time across daylight saving changes.

## Reminder windows

A reminder has a daily window from `begin_time` to `end_time`. It runs every day.

| Case | Window |
|------|--------|
| `begin_time` earlier than `end_time` (07:00 to 09:00) | Same day, 2 hours |
| `begin_time` later than `end_time` (22:00 to 02:00) | Crosses midnight, 4 hours |
| `begin_time` equal to `end_time` | Rejected with 400 |

The window includes `begin_time` and excludes `end_time`.

A reminder is **active** while it is enabled and the current time is inside its window.
A disabled reminder is never active and never generates events.

## Reminder states

Each reminder is always in exactly one state.

| From | To | When | Event |
|------|----|------|-------|
| `waiting` | `firing` | Its window opens while it is enabled | `activation` |
| `firing` | `confirmed` | A confirmation arrives | `confirmation` (with `device_id`) |
| `firing` | `waiting` | Its window ends | `missed` |
| `confirmed` | `waiting` | Its window ends | none |

Confirmation applies only to `firing` reminders. There are no late confirmations: once
the window has ended, the reminder is `waiting` and a confirmation does not reach it.

So each `activation` is normally followed by exactly one `confirmation` or one `missed`
event for the same reminder.

`activation` and `missed` events carry the window boundary as `occurred_at`, even if the
server records them later.

## Edits

Editing or deleting a reminder never creates, changes or removes events, even mid-window.

- Enabling a reminder partway through its window does not make it fire. It stays
  `waiting` until its next window opens.
- Disabling a reminder sets it to `waiting` with no event.
- Changing `begin_time`, `end_time` or `timezone` on a `firing` or `confirmed` reminder
  so that the current time is outside the new window sets it to `waiting` with no event.
  A change that puts the current time inside the new window does not make it fire.
- Deleting a reminder keeps its events.

## Aggregate status

`GET /api/status` returns one value:

| Status | When |
|--------|------|
| `firing` | At least one reminder is `firing` |
| `confirmed` | None is firing, and at least one active reminder is `confirmed` |
| `waiting` | Otherwise |
| `error` | The server cannot work out the status (for example a database fault) |

If a client cannot reach the server at all, the client decides how to show that. The API
does not report it.

## Confirming

`POST /api/confirmations` with `{"device_id": "..."}` confirms every `firing` reminder
and writes one `confirmation` event per reminder, carrying that `device_id`. It replies
with how many it confirmed. A retry is safe: a repeat finds nothing firing and replies
`{"confirmed": 0}`.

## Tokens

| Token | Who holds it | How it is issued | Can do |
|-------|--------------|------------------|--------|
| Admin | Scripts, curl, setup | Server config (as today) | Everything. May confirm with any `device_id` |
| App | A phone or browser | `POST /api/sessions` (login) | Everything. Confirms only as its own `device_id` |
| Light | One physical light | Pairing (below) | `GET /api/status`, `GET /api/reminders`, `GET /api/reminders/{id}`, `POST /api/confirmations` as its own `device_id` |
| Enrollment | Built into the firmware, shared by all lights | Server config | `POST /api/devices/claims` only |

- There is one user, by design: one password, no user accounts.
- The server stores only hashes of app and light tokens. A token is shown once, when it
  is issued.
- Deleting a device revokes its token at once and removes its push subscription. Its
  events keep its `device_id`.
- A light or app confirming with another device's id gets 403.
- Every authenticated call by a light or app updates its `last_seen_at`.
- The web app is served from the same origin as the API, so no CORS headers are needed.

## Devices

Each device has an `id` and a `kind`:

| Kind | Id | Example |
|------|----|---------|
| `light` | `rl-` plus the ESP32 factory MAC (read with `ESP.getEfuseMac()`), lowercase hex | `rl-a1b2c3d4e5f6` |
| `app` | Generated by the server at login | `app-7f3a9c01` |

The id belongs to the board, not the box: a replacement board is a new device.

## Pairing a light

Every light runs the same firmware. `secrets.h` holds only shared values (Wi-Fi, server
URL, enrollment token). Each light keeps its own token in flash (the ESP32 `Preferences`
store), which survives power cuts and reflashing.

1. A light with no stored token sends `POST /api/devices/claims` with its id, using the
   enrollment token. The server records a `pending` light and replies 202. The light
   shows a pairing pattern and repeats the claim every 10 s.
2. You see the pending light in `GET /api/devices` and approve it with
   `POST /api/devices/{id}/approve` and a name.
3. The light's next claim gets 200 with its token, once. It stores the token and starts
   normal operation. Later claims for that id get 409.
4. If the light gets 401 with its token (revoked), it deletes the stored token and goes
   back to step 1.

To pair a light again (for example after its flash was erased), delete the device first.
Rejecting a pending light is a delete too.

## Logging in an app

`POST /api/sessions` with the password and a name creates an `app` device and returns its
id and token. The app keeps the token. To log out, the app deletes its own device.
Repeated wrong passwords are answered with 429 for a while.

## Listing events

`GET /api/events` lists events newest first: by `occurred_at`, then by `id`, both
descending. To read the next page, pass the last event's id as `before_id`. Paging with
`until` instead can skip events, because several events can share one `occurred_at`
(two reminders whose windows open at 07:00).

## Push notifications

The server tells apps about changes with standard Web Push (RFC 8030), signed with VAPID
(RFC 8292). Any browser push service works; Chrome on Android uses Google's. Why no
payload: [decisions/0009-push-without-payload.md](decisions/0009-push-without-payload.md).

1. The app reads the server's public key from `GET /api/push/key`, subscribes in the
   browser, and stores the subscription with `PUT /api/devices/{own id}/push`. It sends
   it again whenever the browser's subscription changes.
2. Whenever the set of `firing` reminders changes, the server sends one push to every
   stored subscription. That is: a window opens, a confirmation arrives, a window ends
   while firing, or an edit, disable or delete takes a reminder out of `firing`.
3. The push has **no payload**. The app's service worker fetches `GET /api/reminders`
   with its own token and builds the notification from the reminders that are `firing`.

Each push is sent with these headers:

| Header | Value | Why |
|--------|-------|-----|
| `TTL` | `3600` | A phone offline for over an hour learns the state when the app opens |
| `Urgency` | `high` | Delivered at once, even when the phone is idle |
| `Topic` | `status` | A push not yet delivered is replaced by the newer one, not queued behind it |
| `Authorization` | `vapid t=<JWT>, k=<public key>` | VAPID. The JWT is ES256, `sub` is the server's own `https://` origin |

The push service's reply decides what happens to the subscription:

| Reply | Server does |
|-------|-------------|
| 201 | Nothing |
| 404 or 410 | Deletes the subscription (the browser dropped it) |
| 429 or 5xx | Tries once more a minute later, then gives up for this change |

Pushes are sent in the background: a confirmation's reply never waits for them. A push
that never arrives is not an error; the app still shows the right state when it is
opened.

Only `app` devices can hold a subscription. Replacing the server's key pair ends every
subscription; apps subscribe again when they see a new key.

## Not covered yet

- Local times that do not exist or happen twice on daylight saving change days (for
  example 02:30 in March).
- Windows the server was down for.
