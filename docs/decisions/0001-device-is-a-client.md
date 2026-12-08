# 0001: The device is an HTTP client, not a server

Date: 2026-12-08. Status: accepted.

## Context
The light must be controlled from a web app that also tracks reminders and completions.
The device sits on a home Wi-Fi network behind a router.

## Decision
The device polls the web app (`GET /api/light`) and reports completions
(`POST /api/completions`). It does not run an HTTP server.

## Consequences
- The web app needs no route into the home network (no port forwarding or tunnel to the
  device).
- State changes show up after up to one poll interval (default 10 s).
- The server is the single source of truth; the device only shows state and reports
  button presses.
- A completion reported while offline must be retried, so the server's completion
  endpoint must be idempotent.
