# 0009: Web Push without payload, signed with the openssl command

Date: 2026-12-09. Status: accepted, not implemented.

## Context
The phone app must show a notification when a reminder fires, even when the app is
closed. Web Push is the standard way for an installed web app (PWA) on Android, and
needs no Firebase account: the server signs each push with its own VAPID key (ES256).

A push with a payload must also be encrypted (RFC 8291: ECDH on P-256, HKDF, AES-GCM).
Python's standard library has none of that, and the server is stdlib-only
([0004](0004-stdlib-python-server.md)).

## Decision
- Send pushes with no payload. The service worker fetches `GET /api/reminders` when one
  arrives and builds the notification itself. Details in
  [../api-v2.md](../api-v2.md) ("Push notifications").
- Sign the VAPID JWT by running `openssl dgst -sha256 -sign` with the private key, and
  cache each JWT for 12 hours per push service. No crypto is written by hand.
- Push whenever the set of firing reminders changes, not only when a window opens, so the
  phone's notification matches the light after a confirmation on another device.

Considered: installing `python3-cryptography` (or `pywebpush`) for encrypted payloads.
It saves one fetch per push but adds the server's first dependency.

## Consequences
- The server needs the `openssl` command (installed on Fedora) and a VAPID private key in
  its config.
- Every push costs the phone one extra request to the server.
- The browser subscription keys (`p256dh`, `auth`) are stored anyway, so payloads can be
  added later without apps subscribing again.
