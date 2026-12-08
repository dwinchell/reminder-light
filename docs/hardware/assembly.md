# Assembly

Status: untested (2026-12-08). Parts are on order. Box dimensions below are calculated
from published sizes; check the fit with the lid held on before drilling.

Wiring details are in [wiring.md](wiring.md). Do the bench test in
[../testing.md](../testing.md) before putting anything in the box.

## Breadboard

1. **Lay out the breadboard.** Peel the backing off the self-adhesive breadboard only
   when you are ready to stick it down. Leave it loose for bench testing.
2. **Seat the Nano.** Press it into one end so it straddles the center gap, with the
   USB-C port at the end so the cable reaches. Note which breadboard rows D2, D3, D4 and
   GND land in.
3. **Add the resistors.** One 220 ohm resistor from the D2 row to an empty row, one from
   the D3 row to another empty row.
4. **Add the LEDs.** Red LED long leg in the row at the far end of the D2 resistor, short
   leg in a row on the GND rail side. Same for green with the D3 resistor.
5. **Add the button.** Across the center gap near the LEDs. One jumper from one side to
   D4, another from the other side to the GND rail.
6. **Connect GND.** Jumper from a GND pin on the Nano to the GND rail.
7. **Bench test** per [../testing.md](../testing.md).

## Box

8. **Make the riser.** The box is 39 mm deep inside. The breadboard is 8.5 mm thick, the
   LEDs stand about 9 mm above it, and the Nano's USB-C port is the tallest point at
   about 16 mm above the breadboard's bottom. Start with a riser of 18-20 mm and hold the
   lid over everything. The Nano should clear the lid by a few mm and the LED tops should
   sit just below it.
9. **Mark and drill the lid.** With everything in place, hold the lid over it and mark
   the centers: about 5.5-6 mm holes per LED, about 9 mm for the button. Test-fit before
   drilling more.
10. **Cut the USB notch.** File or cut a notch in the box wall at the Nano's end for the
    USB-C plug.
11. **Fix everything in place.** Stick the breadboard to the top of the riser and the
    riser to the box floor. Close the lid with its screws.
12. **Mount it.** Tape works for prototyping.
