# Web app (PWA)

Status: built 2026-12-09. 23 unit tests pass (Node 22). Walked through end to end in
headless Chromium (phone viewport) against the local server: sign in, add, edit,
switch off and delete reminders, a reminder firing and being confirmed, the event log,
approving a pending light, sign out. Deployed by the workflow and installed on a
desktop browser 2026-12-09. Push notifications added 2026-12-09: in headless Chromium,
"Turn on" stores the subscription on the server, and a push delivered to the service
worker shows "Morning meds" with a Confirm action, then "Morning meds confirmed". The
browser's real subscribe and Google's push service could not be reached from the test
machine, and the notification's Confirm button was not pressed there. Not yet tried on
the Galaxy S22.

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

## Notifications

The Now screen shows a "Turn on" banner until notifications are on (or explains how to
unblock them). Turning on asks for permission, subscribes the browser with the server's
key and stores the subscription on the server; the ⋮ menu then has "Turn off
notifications". Signing out drops the subscription with the device.

When a reminder fires, is confirmed or is missed, the server pushes an empty message
([api-v2.md](api-v2.md), "Push notifications"). The service worker fetches the reminders
and shows one notification, always replacing the last one:

| Situation | Notification |
|-----------|--------------|
| One reminder due | Its name and description, Confirm button, stays until handled, vibrates |
| Several due | "N reminders due", their names, Confirm all |
| Nothing due any more | Silent: "Meds confirmed", "Meds no longer due" or "Reminders updated" |
| Reminders can't be fetched | "A reminder may be due" (or "signed out" after a 401) |

Confirm in the notification confirms everything due as this device, without opening the
app. Tapping the notification opens the app. An open app refreshes when a push arrives.

On Android, Chrome delivers the push even when the app is closed. Battery saving for
Chrome can delay it; set Chrome's battery use to Unrestricted if notifications arrive
late.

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
| `web/push.js` | Permission, the browser's push subscription, telling the server |
| `web/notify.js` | What a notification says (pure) |
| `web/sw.js` | Caches the app files so it opens offline (never `/api/`); shows notifications and handles their Confirm button |
| `web/tools/dev_server.py` | Local only: serves `web/` and forwards `/api/` to a server |

A new app file must be added to `APP_FILES` in `web/sw.js`; a test fails otherwise.

## Run it locally

Start the server (see [server.md](server.md)), then in another terminal:

```bash
python web/tools/dev_server.py --api http://127.0.0.1:8080 --port 8000
```

Open `http://localhost:8000` and sign in with `APP_PASSWORD`. Browsers allow push on
`localhost` without HTTPS; start the server with a VAPID key ([server.md](server.md))
to try it.

## Tests

```bash
cd web && node --test
```

## Not done yet

- Try notifications on the Galaxy S22, including Confirm from the notification.
