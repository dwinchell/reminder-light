# Server

Status: **built, tested by automated tests only** (16 tests pass on Python 3.10, Windows,
2026-12-08). Not deployed, tested with the device in simulation only ([testing.md](testing.md)). The contract is in
[api.md](api.md).

`server/reminder_server.py` is a single file using only the Python standard library
(`http.server` and `sqlite3`), so there is nothing to install. It is API only: there is no
web UI yet. Why this shape: [decisions/0004-stdlib-python-server.md](decisions/0004-stdlib-python-server.md).

## What it does

- Holds the current state (`off`, `red`, `green`) and `reminder_id` in SQLite, so both
  survive a restart.
- Implements every endpoint in [api.md](api.md) with a separate device token and admin
  token (401 for a missing or wrong token, 403 for the device token on admin endpoints).
- Records each completion (reminder id, source, UTC time) once per occurrence, and turns
  the light green when the completion matches the red reminder.
- Lists completions for the admin with `GET /api/completions`.

## Configuration

| Variable | Default | Notes |
|----------|---------|-------|
| `DEVICE_TOKEN` | none (required) | Same value as `DEVICE_TOKEN` in the device's `secrets.h` |
| `ADMIN_TOKEN` | none (required) | Must differ from the device token |
| `DB_PATH` | `server/reminder_light.db` | SQLite file; gitignored |
| `HOST` | `127.0.0.1` | Use `0.0.0.0` to accept connections from the LAN |
| `PORT` | `8080` | |

## Run

Bash:

```bash
cd server
DEVICE_TOKEN=... ADMIN_TOKEN=... python reminder_server.py
```

PowerShell:

```powershell
cd server; $env:DEVICE_TOKEN="..."; $env:ADMIN_TOKEN="..."; python reminder_server.py
```

It logs each request and every state change or completion to stderr.

## Test

```bash
cd server
python -m unittest -v
```

The tests start the server on a random local port with a temporary database and cover
auth, validation, idempotent completions, the per-occurrence rule and restart persistence.
For manual checks with `curl`, see [testing.md](testing.md).

## HTTPS and hosting

The server speaks plain HTTP. Put it behind something that terminates HTTPS, for example
a reverse proxy (Caddy, nginx) or a Cloudflare Tunnel, and keep `HOST=127.0.0.1` so only
the proxy can reach it. It must be always on and reachable from the device; the device
cannot reach a server on your private network unless it is on the same Wi-Fi (in that
case `http://<lan-ip>:8080` with `HOST=0.0.0.0` works for bench testing, without TLS).

The chosen hosting is one EC2 instance with Caddy, built by Terraform: see
[deploy-aws.md](deploy-aws.md).

## Tokens

Generate two long random secrets and keep them out of git:

```bash
openssl rand -hex 32   # run twice: one device token, one admin token
```

Put the device token in the device's `secrets.h` and in the server's environment. Keep
the admin token only with the scheduler and the server.

## Scheduling reminders

The web app (or any scheduler) sets the state with the admin token. For example, a cron
entry at 8:00 that turns the light red:

```cron
0 8 * * * curl -s -X PUT -H "Authorization: Bearer $ADMIN_TOKEN" -H "Content-Type: application/json" -d '{"state":"red","reminder_id":"morning-meds"}' https://your-server/api/light
```

and one at 21:00 that clears it:

```cron
0 21 * * * curl -s -X PUT -H "Authorization: Bearer $ADMIN_TOKEN" -H "Content-Type: application/json" -d '{"state":"off"}' https://your-server/api/light
```

In the real web app the schedule will live in the app rather than in cron.
