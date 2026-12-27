# 0007: Ignore the button while Wi-Fi is down

Date: 2026-12-08. Status: replaced by [0014](0014-one-led.md).

## Context
While Wi-Fi is down, `connectWifi()` blocks for up to 20 s per attempt and blinks both
LEDs. The button is only read between attempts. The simulation showed that a normal press
was never seen, but a press held across an attempt (about 20 s) was accepted. It turned
the light green and was reported after Wi-Fi came back. The outcome depended on how long
the button was held, which nobody would expect.

## Decision
A button press while Wi-Fi is not connected changes nothing: no state change, no
completion queued. The sketch logs `Ignored: no WiFi`. The error pattern (both LEDs
blinking, see [0009](0009-light-display-for-reminders-api.md)) is the signal that
something is wrong and should be investigated.

## Consequences
- Same result however long the button is held.
- A reminder done during an outage is not recorded. Press the button again once the
  light stops blinking.
- If this should change later (for example queueing offline presses), `connectWifi()`
  must stop blocking so a normal press is seen at all.
