# Wiring

Status: untested on hardware (2026-12-27). The pins match the firmware constants.

Use the pin labels printed on the board's silkscreen, not physical positions.

## Pin assignments

| Function | Pin | Firmware constant |
|----------|-----|-------------------|
| LED | D2 | `PIN_LED` |
| Button | D4 | `PIN_BUTTON` |

If you change a pin, change it in `arduino/ReminderLight/ReminderLight.ino` and here.

## Connections

| Part | Connects to |
|------|-------------|
| LED long leg (anode) | one end of a 220 ohm resistor |
| Other end of that resistor | pin D2 |
| LED short leg (cathode) | GND |
| Button, one side | pin D4 |
| Button, other side | GND |

## Notes

- Red or green both work. Leave out the blue ones ([bom.md](bom.md)).
- The LED needs its resistor, or it can burn out or damage the pin.
- The long leg of an LED is positive and faces the resistor and pin. If the LED does not
  light, flip it.
- The button needs no external resistor. The firmware enables the internal pull-up, so a
  press connects D4 to GND (reads LOW).
- The 12 mm button has four legs connected in pairs. Place it across the breadboard's
  center gap and use two diagonally opposite legs.
- GND can be shared along one breadboard power rail.
