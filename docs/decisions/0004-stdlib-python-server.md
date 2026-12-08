# 0004: Server is one stdlib Python file with SQLite

Date: 2026-12-08. Status: accepted.

## Context
The server only needs four small JSON endpoints, one row of state and a completions log,
serving one device and one scheduler.

## Decision
Write it in Python with only the standard library: `http.server.ThreadingHTTPServer` for
HTTP and `sqlite3` for storage, in `server/reminder_server.py`. HTTPS is left to a reverse
proxy or tunnel in front of it.

Completions are deduplicated per occurrence of a reminder (see [../api.md](../api.md)), not
per `reminder_id` forever, so a reminder id reused daily (for example `morning-meds` from
cron) is counted each day.

## Consequences
- Nothing to install; runs anywhere with Python 3.10+.
- State survives restarts.
- `http.server` is not built for heavy traffic. That is fine for one device; if the web
  app grows a UI and many users, move to a framework (Flask or FastAPI) behind the same
  contract.
