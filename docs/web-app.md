# Web app (PWA)

Status: built 2026-12-09. 17 unit tests pass (Node 22). Walked through end to end in
headless Chromium (phone viewport) against the local server: sign in, add, edit,
switch off and delete reminders, a reminder firing and being confirmed, the event log,
approving a pending light, sign out. Not deployed, not tried on the Galaxy S22. No push
notifications yet: the app refreshes while open.

An installable web app for the phone, in `web/`. It uses the reminders API
([api-v2.md](api-v2.md)) from the same origin as the server, so it needs no CORS and no
build step.

## Screens

| Screen | Reached from | What it does |
|--------|--------------|--------------|
| Now | Opens first; ☰ drawer | One large card: red "Due now" with a Confirm button, green "Done" with who confirmed, or "Nothing due" with the next window. Refreshes every 30 s while open and when the app comes back to the foreground |
| Reminders | ☰ drawer | List with an on/off switch per reminder. + New and tap-to-edit open a sheet; Delete is in the sheet (tap twice) |
| Event log | ☰ drawer | Events newest first, grouped by day, filtered by reminder and type. Load more adds 50, up to the API's 500 |
| Devices | ⋮ menu | Approve or reject a pending light, revoke a device. This device signs out from the menu instead |

## Signing in registers the phone

The sign-in sheet asks for the app password and a device name. `POST /api/sessions`
creates an `app` device; its id and token are kept in IndexedDB. Any 401 later means
the device was revoked: the app forgets the token and shows the sign-in sheet. Sign out
deletes the device on the server first.

## Code layout

Same structure as the tracker app: vanilla ES modules, no build, one `mountX(root, ctx)`
per screen.

| Path | Role |
|------|------|
| `web/app.js` | Composition root: sign-in gate, drawer, menu, view switching |
| `web/api.js` | The only code that calls the server |
| `web/session.js`, `web/idb.js` | Device id and token, stored in IndexedDB |
| `web/time.js` | Window text, time left, next window (pure) |
| `web/now/`, `web/reminders/`, `web/events/`, `web/devices/` | One folder per screen |
| `web/shell/` | Drawer, menu, sign-in sheet, offline strip |
| `web/sw.js` | Caches the app files so it opens offline; never caches `/api/` |
| `web/tools/dev_server.py` | Local only: serves `web/` and forwards `/api/` to a server |

A new app file must be added to `APP_FILES` in `web/sw.js`; a test fails otherwise.

## Run it locally

Start the server (see [server.md](server.md)), then in another terminal:

```bash
python web/tools/dev_server.py --api http://127.0.0.1:8080 --port 8000
```

Open `http://localhost:8000` and sign in with `APP_PASSWORD`.

## Tests

```bash
cd web && node --test
```

## Not done yet

- Push notifications (contract in [api-v2.md](api-v2.md), "Push notifications").
- Deployment: a GitHub Actions workflow uploads `web/` to S3 and the instance pulls it;
  Caddy serves it at `/`. Terraform provides only the bucket and roles.
