# 0009: How the light shows the reminders API

Date: 2026-12-09. Status: accepted, not tested on hardware.

## Context
The reminders API ([../api-v2.md](../api-v2.md)) returns an aggregate status (`waiting`,
`firing`, `confirmed`, `error`) and leaves it to each client how to show it, and how to
show a server it cannot reach. The light has only a red LED, a green LED and a button,
and must also show that it is not paired yet.

## Decision
- `waiting` is off, `firing` is red, `confirmed` is green, as the old `off`, `red`,
  `green` states were.
- `error` and an unreachable server both keep the last state shown, as a failed poll
  always has. The serial log says which. A reminder that is firing stays red.
- Not paired: red and green take turns every 500 ms. This differs from the Wi-Fi
  pattern (both blink together) and from any steady state.
- The button confirms only while the light is red, Wi-Fi is up and the light is paired.
- A confirmation that fails with a network error or 5xx is retried every 5 s. A 401
  means the token was revoked: the light forgets it and pairs again. Any other 4xx is
  dropped, because a retry cannot succeed.

## Consequences
- A server fault never turns a firing light off or green by itself.
- A server fault is not visible on the light; check the serial log or the server.
- Revoking a light (deleting its device) puts it straight back into pairing.
