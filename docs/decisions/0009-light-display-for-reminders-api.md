# 0009: How the light shows the reminders API

Date: 2026-12-09. Status: replaced by [0014](0014-one-led.md).

## Context
The reminders API ([../api-v2.md](../api-v2.md)) returns an aggregate status (`waiting`,
`firing`, `confirmed`, `error`) and leaves it to each client how to show it, and how to
show a server it cannot reach. The light has only a red LED, a green LED and a button,
and must also show that it is not paired yet.

## Decision
Patterns chosen by Dillon on 2026-12-09 (all blinks 500 ms on, 500 ms off):

| Pattern | Meaning |
|---------|---------|
| Steady green | `waiting` |
| Blinking red | `firing` |
| Blinking green | `confirmed` |
| Both blink together | Any error |
| Red and green in turn | Pairing |

- Steady green means the light is working and nothing is due, so a dark light always
  means no power or a fault.
- "Any error" covers no Wi-Fi, a failed poll (server unreachable, 5xx), status `error`,
  an unexpected reply, a confirmation that could not be delivered yet, and a refused
  pairing claim (wrong enrollment token, 409). The serial log says which.
- During an error the light keeps the last status it got. The button confirms when that
  status was `firing` and Wi-Fi is up, so a press while the server is down is queued and
  retried. The light shows blinking green at once, then the error pattern until the
  confirmation is delivered.
- A confirmation that fails with a network error or 5xx is retried every 5 s. A 401
  means the token was revoked: the light forgets it and pairs again. Any other 4xx is
  dropped, because a retry cannot succeed.

## Consequences
- A server fault is visible on the light, and never turns a firing light green or off by
  itself.
- While the server is down, the light cannot show whether a reminder is firing. Only the
  serial log has the last known status.
- Revoking a light (deleting its device) puts it straight back into pairing.
