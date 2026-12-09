# Server

Status: **implements the reminders API ([api-v2.md](api-v2.md), [openapi.yaml](openapi.yaml)),
tested by automated tests only** (70 tests pass on Python 3.13, Linux, 2026-12-09, push
included;
`server/smoke_test.sh` passes 36 checks against a local run the same day). Not yet
deployed: the AWS server still runs the previous version ([api.md](api.md)), and the
firmware still speaks [api.md](api.md) until it is moved too.

`server/reminder_server.py` is a single file using only the Python standard library
(`http.server`, `sqlite3`, `zoneinfo`), so there is nothing to install on Linux or macOS.
On Windows, run `pip install tzdata` once: Python there has no time zone database. It is
API only: there is no web UI yet. Why this shape:
[decisions/0004-stdlib-python-server.md](decisions/0004-stdlib-python-server.md).

## What it does

- Stores reminders, events and devices in SQLite, so everything survives a restart.
- Applies window boundaries: before every request, and every 10 s from a scheduler
  thread, it moves reminders between `waiting`, `firing` and `confirmed` and writes
  `activation` and `missed` events, as [api-v2.md](api-v2.md) describes.
- Checks every token: the admin token and enrollment token from its configuration, and
  per-device tokens for lights and apps, which it stores only as SHA-256 hashes.
- Pairs lights (claim, approve, deliver the token once) and logs in apps with the
  password. After 5 wrong passwords in 15 minutes, logins get 429 until the 15 minutes
  pass. The counter is shared by all clients, because there is one user and the proxy
  hides client addresses.
- Sends Web Push to every app with a stored subscription whenever the set of firing
  reminders changes ([api-v2.md](api-v2.md), "Push notifications"), from a background
  thread so requests never wait on a push service. VAPID JWTs are signed by the
  `openssl` command (the standard library has no elliptic curves), so push needs
  `openssl` on the PATH.

A database from the previous version keeps its old `light` and `completions` tables;
the server ignores them.

## Configuration

| Variable | Default | Notes |
|----------|---------|-------|
| `ADMIN_TOKEN` | none (required) | For scripts, curl and setup. Can do everything |
| `ENROLLMENT_TOKEN` | none (required) | Shared by every light's firmware; can only claim. Must differ from the admin token |
| `APP_PASSWORD` | none (required) | The password apps log in with |
| `VAPID_PRIVATE_KEY` | none (push off) | P-256 private key, PEM. Without it `GET /api/push/key` answers 503 and nothing is pushed |
| `VAPID_SUBJECT` | none | Required with the key: `https://<your host>` or `mailto:<address>`. Push services contact it about problems |
| `DB_PATH` | `server/reminder_light.db` | SQLite file; gitignored |
| `HOST` | `127.0.0.1` | Use `0.0.0.0` to accept connections from the LAN |
| `PORT` | `8080` | |

## Run

Create a push key once, if you want push notifications:

```bash
openssl ecparam -name prime256v1 -genkey -noout -out vapid.pem
```

```bash
cd server
ADMIN_TOKEN=... ENROLLMENT_TOKEN=... APP_PASSWORD=... python reminder_server.py
```

With push:

```bash
cd server
VAPID_PRIVATE_KEY="$(cat vapid.pem)" VAPID_SUBJECT=mailto:you@example.com \
  ADMIN_TOKEN=... ENROLLMENT_TOKEN=... APP_PASSWORD=... python reminder_server.py
```

It logs each request, each reminder that fires, is missed or is confirmed, and each
pairing and login to stderr.

## Test

```bash
cd server
python -m unittest -v
```

The tests start the server on a random local port with a temporary database and a fake
clock. They cover reminder CRUD and validation, windows (including ones that cross
midnight, a daylight saving change and other time zones), every state change and event
in [api-v2.md](api-v2.md), edits mid-window, aggregate status, event filters, every
token kind's rights, pairing, app login and its rate limit, restart persistence, and
(in `test_push.py`) VAPID signing checked with `openssl`, event paging, and push against
a fake push service: what triggers a push, its headers, dropping a subscription on 404
or 410, and one retry on 429 or 5xx.
For a deployed server, see [testing.md](testing.md).

## HTTPS and hosting

The server speaks plain HTTP. Put it behind something that terminates HTTPS, for example
a reverse proxy (Caddy, nginx) or a Cloudflare Tunnel, and keep `HOST=127.0.0.1` so only
the proxy can reach it. It must be always on and reachable from the lights; a light
cannot reach a server on your private network unless it is on the same Wi-Fi (in that
case `http://<lan-ip>:8080` with `HOST=0.0.0.0` works for bench testing, without TLS).

The chosen hosting is one EC2 instance with Caddy, built by Terraform: see
[deploy-aws.md](deploy-aws.md).

## Secrets

Generate the admin token, the enrollment token and the app password, and keep them out
of git:

```bash
openssl rand -hex 32   # run three times: admin token, enrollment token, app password
```

The enrollment token goes into the firmware's `secrets.h` (the same for every light).
Keep the admin token with your scripts and the server. Lights and apps get their own
tokens from the server ([api-v2.md](api-v2.md), "Pairing a light" and "Logging in an app").

## Reminders and pairing with curl

Create a reminder (times are local to `timezone`, default `America/New_York`):

```bash
curl -s -X POST -H "Authorization: Bearer $ADMIN_TOKEN" -H "Content-Type: application/json" -d '{"name":"Morning meds","begin_time":"07:00","end_time":"09:00"}' "$SERVER/api/reminders"
```

List devices, including lights waiting to be paired:

```bash
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" "$SERVER/api/devices"
```

Approve a pending light (use its id from the list):

```bash
curl -s -X POST -H "Authorization: Bearer $ADMIN_TOKEN" -H "Content-Type: application/json" -d '{"name":"Desk light"}' "$SERVER/api/devices/rl-a1b2c3d4e5f6/approve"
```

Recent events:

```bash
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" "$SERVER/api/events?limit=20"
```

Write `since` and `until` with `Z` (for example `2026-12-08T12:00:00Z`): a `+` in a query
string reads as a space.

## Limits

- Windows that open and close while the server is stopped are skipped: they get no
  `activation` or `missed` event. A window that opened while it was stopped and is still
  open when it starts fires then, with the window start as `occurred_at`.
  [api-v2.md](api-v2.md) leaves both cases open ("Not covered yet").
- Local times that do not exist or happen twice on a daylight saving change day are
  read with Python's default (`fold=0`): 02:30 on a spring-forward day is treated as
  03:30.
