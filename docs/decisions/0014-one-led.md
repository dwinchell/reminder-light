# 0014: One LED

Status: accepted when this change merges (written 2026-12-27). Not tested on hardware.
Replaces [0009](0009-light-display-for-reminders-api.md) (two LEDs) and
[0007](0007-ignore-button-while-offline.md) (button while Wi-Fi is down).

## Context
Dillon asked for a simpler sketch: blink one LED while a reminder is firing, and blink it in
distinct patterns for no internet connection and for a server error.

## Decision
- One LED, dark when there is nothing to do. The patterns are in
  [../firmware.md](../firmware.md), "Behavior".
- "No connection" is no Wi-Fi or no reply at all. "Server error" is any reply that is not a
  usable status. The light does not test the internet separately, so a server that is
  switched off also shows as no connection.
- A light that is not paired shows the server error pattern. It has no pattern of its own.
- The button stays. A press that cannot be delivered is not queued: the reminder is still
  firing on the server, so the light blinks again when the connection is back.
- The LED and the button run from a timer (`Ticker`, part of the board package). Before, the
  blinking froze during every request, up to several seconds when the server was down.

## Consequences
- A dark light can also mean no power. The LED comes on for a second at power-up.
- "Done" and "nothing due" look the same.
- After an outage, a reminder confirmed during it has to be confirmed again.
