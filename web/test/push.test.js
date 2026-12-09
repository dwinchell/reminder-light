// Notifications: what the service worker shows for a push, the Now banner, and
// the key decoding for subscribe().
import assert from "node:assert/strict";
import { test } from "node:test";
import { describePushBanner } from "../now/index.js";
import { TAG, fallbackNotification, notificationFor } from "../notify.js";
import { keyBytes } from "../push.js";

function reminder(fields) {
  return {
    id: "rem-1",
    name: "Meds",
    description: "Two pills",
    end_time: "09:00",
    active: true,
    state: "waiting",
    ...fields,
  };
}

test("one firing reminder: its name, a Confirm action, and it stays on screen", () => {
  const { title, options } = notificationFor([reminder({ state: "firing" }), reminder({ id: "rem-2" })]);
  assert.equal(title, "Meds");
  assert.equal(options.body, "Two pills");
  assert.equal(options.tag, TAG);
  assert.equal(options.requireInteraction, true);
  assert.equal(options.renotify, true);
  assert.deepEqual(options.actions, [{ action: "confirm", title: "Confirm" }]);
  assert.deepEqual(options.data.firing, [{ id: "rem-1", name: "Meds" }]);
  assert.equal(notificationFor([reminder({ state: "firing", description: "" })]).options.body, "Due until 09:00");
});

test("several firing reminders: a count and Confirm all", () => {
  const { title, options } = notificationFor([
    reminder({ state: "firing" }),
    reminder({ id: "rem-2", name: "Vitamins", state: "firing" }),
  ]);
  assert.equal(title, "2 reminders due");
  assert.equal(options.body, "Meds, Vitamins");
  assert.equal(options.actions[0].title, "Confirm all");
});

test("nothing firing: a quiet note on what became of the shown reminders", () => {
  const previous = { firing: [{ id: "rem-1", name: "Meds" }] };
  const confirmed = notificationFor([reminder({ state: "confirmed" })], previous);
  assert.equal(confirmed.title, "Meds confirmed");
  assert.equal(confirmed.options.silent, true);
  assert.equal(confirmed.options.actions, undefined);
  assert.deepEqual(confirmed.options.data, previous);
  assert.equal(notificationFor([reminder()], previous).title, "Meds no longer due");
  assert.equal(notificationFor([], previous).title, "Meds no longer due");
  assert.equal(notificationFor([reminder()]).title, "Nothing due");

  const two = notificationFor([reminder({ state: "confirmed" })], {
    firing: [...previous.firing, { id: "rem-2", name: "Vitamins" }],
  });
  assert.equal(two.title, "Reminders updated");
  assert.equal(two.options.body, "Meds confirmed, Vitamins no longer due");
});

test("fallbacks when the reminders can't be fetched", () => {
  assert.equal(fallbackNotification(401).title, "Reminder Light signed out");
  assert.equal(fallbackNotification(0).title, "A reminder may be due");
  assert.equal(fallbackNotification(500).options.tag, TAG);
});

test("the Now banner offers to turn notifications on, or explains a block", () => {
  assert.equal(describePushBanner("off").button, "Turn on");
  assert.equal(describePushBanner("blocked").button, null);
  assert.match(describePushBanner("blocked").text, /blocked/);
  for (const state of ["on", "unavailable", "unsupported"]) {
    assert.equal(describePushBanner(state), null);
  }
});

test("keyBytes decodes base64url without padding", () => {
  assert.deepEqual([...keyBytes("AQID_-8")], [1, 2, 3, 255, 239]);
  assert.equal(keyBytes("BA" + "A".repeat(85)).length, 65);
});
