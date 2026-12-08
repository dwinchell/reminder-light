# Testing and troubleshooting

Status: none of these have been run yet (2026-12-08). Update [status.md](status.md) as
they pass.

In the commands below, set `SERVER`, `DEVICE_TOKEN` and `ADMIN_TOKEN` in your shell first.

## 1. Device alone (no server)

1. Upload the sketch with real Wi-Fi settings. Open the serial monitor at 115200 baud.
2. On boot the red LED then the green LED flash once, then both blink while Wi-Fi
   connects.
3. Serial shows `Connected. IP address: ...`. With no server running, you will see
   `Poll failed, HTTP -1` every 10 s. That is expected.
4. Wiring check: the LEDs flashing at boot proves both LED circuits. Pressing the button
   prints `Button pressed`.

## 2. Server alone

The automated tests (`cd server && python -m unittest -v`) cover the checks below and
pass (2026-12-08). Repeat them with `curl` against the deployed server:

```bash
curl -s -H "Authorization: Bearer $DEVICE_TOKEN" "$SERVER/api/light"
# expect: {"state":"off", ...}

curl -s -X PUT -H "Authorization: Bearer $ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"state":"red","reminder_id":"test1"}' "$SERVER/api/light"
# expect: {"state":"red","reminder_id":"test1"}
```

| Check | Expect |
|-------|--------|
| Request with no token or the wrong token | 401 |
| `PUT /api/light` with the device token | 403 |
| `POST /api/completions` twice with the same `reminder_id` | 2xx both times, one recorded completion |

## 3. Device and server together

1. **Red.** Set the state to red. Within about 10 s the red LED comes on.
2. **Button.** Press the button while red. The light turns green right away, and the
   server records one completion for that `reminder_id`.
3. **Reset.** Set the state to `off`. The light goes dark within about 10 s.
4. **Offline completion.** With the light red, stop the server (or cut Wi-Fi), press the
   button, then restore it. The light stays green, and the completion arrives within
   about 5 s of the server coming back, once.
5. **Power loss.** Unplug and replug the board. It rejoins Wi-Fi and shows the server's
   current state.

## Troubleshooting

| Symptom | Likely cause |
|---------|--------------|
| Computer does not see the board | Charge-only USB cable; try another. Or double-tap reset |
| No LED lights | LED backwards, missing resistor, or wrong breadboard row |
| Both LEDs blink forever | Wi-Fi name or password wrong, or a 5 GHz-only network |
| Light never changes | Wrong `SERVER_URL`, token mismatch, or server unreachable (check serial for `Poll failed, HTTP ...`) |
| `Poll failed, HTTP 401` | Wrong or missing `DEVICE_TOKEN` |
| `Unexpected reply: ...` | Server reply is not the shape in [api.md](api.md) |
| Button does nothing | It only acts while the light is red; check the D4 and GND wiring |
| Light lags a server change | Normal; the device polls every 10 s |
| Works on the bench, not in the box | Box too shallow or a wire pulled out; check riser height and re-seat the Nano |
