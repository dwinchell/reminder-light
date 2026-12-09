// Pure parts of the views. The modules import only other modules at load
// time, so they load in Node without a DOM.
import assert from "node:assert/strict";
import { test } from "node:test";
import { query } from "../api.js";
import { lastSeen, sortDevices } from "../devices/index.js";
import { describeEvent, groupByDay } from "../events/index.js";
import { describeNow } from "../now/index.js";
import { reminderFields, windowHint } from "../reminders/form.js";
import { stateChip } from "../reminders/index.js";

const NY = "America/New_York";
const morning = new Date("2026-12-08T12:18:00Z"); // 07:18 in New York

function reminder(fields) {
  return {
    id: "rem-00000001",
    name: "Meds",
    description: "Two pills",
    enabled: true,
    begin_time: "07:00",
    end_time: "09:00",
    timezone: NY,
    active: true,
    state: "waiting",
    ...fields,
  };
}

test("Now shows firing reminders with time left and one confirm button", () => {
  const view = describeNow(
    [reminder({ state: "firing" }), reminder({ id: "rem-2", name: "Vitamins", state: "firing" })],
    { now: morning },
  );
  assert.equal(view.status, "firing");
  assert.equal(view.confirm, "Confirm all (2)");
  assert.equal(view.items[0].meta, "07:00 to 09:00 · 1 h 42 min left");
  assert.equal(describeNow([reminder({ state: "firing" })], { now: morning }).confirm, "Confirm");
});

test("Now says who confirmed", () => {
  const confirmations = new Map([["rem-00000001", { device: "Desk light", at: "2026-12-08T12:12:00Z" }]]);
  const view = describeNow([reminder({ state: "confirmed" })], { confirmations, now: morning, timeZone: NY });
  assert.equal(view.status, "confirmed");
  assert.equal(view.items[0].meta, "Confirmed by Desk light at 07:12");
  assert.equal(view.confirm, undefined);
});

test("Now names the next reminder, or why there is none", () => {
  const evening = reminder({ name: "Evening", begin_time: "21:00", end_time: "22:00", active: false });
  assert.equal(describeNow([evening], { now: morning }).note, "Next: Evening at 21:00, in 13 h 42 min");
  assert.match(describeNow([], { now: morning }).note, /No reminders yet/);
  assert.equal(describeNow([reminder({ enabled: false, active: false })], { now: morning }).note, "All reminders are off.");
});

test("reminder form validates and sends only changed fields", () => {
  const values = {
    name: " Meds ",
    description: "",
    begin_time: "22:00",
    end_time: "02:00",
    enabled: true,
    timezone: "",
  };
  assert.deepEqual(reminderFields(values).fields, {
    name: "Meds",
    description: "",
    begin_time: "22:00",
    end_time: "02:00",
    enabled: true,
    timezone: NY,
  });
  assert.match(reminderFields({ ...values, name: "" }).error, /name/);
  assert.match(reminderFields({ ...values, end_time: "22:00" }).error, /differ/);
  const original = reminder({ begin_time: "22:00", end_time: "02:00", description: "" });
  assert.deepEqual(reminderFields({ ...values, enabled: false }, original).fields, { enabled: false });
  assert.equal(windowHint("22:00", "02:00"), "4 h, 22:00 to 02:00, crosses midnight. Every day.");
});

test("reminder chips show Off for disabled reminders", () => {
  assert.deepEqual(stateChip(reminder({ enabled: false })), { text: "Off", kind: "off" });
  assert.deepEqual(stateChip(reminder({ state: "firing" })), { text: "Due", kind: "firing" });
});

test("event log groups by local day and names devices", () => {
  const events = [
    { id: 3, reminder_id: "rem-1", type: "confirmation", occurred_at: "2026-12-08T12:12:00Z", device_id: "rl-a1b2c3d4e5f6" },
    { id: 2, reminder_id: "rem-1", type: "activation", occurred_at: "2026-12-08T12:00:00Z", device_id: null },
    { id: 1, reminder_id: "rem-gone", type: "missed", occurred_at: "2026-12-08T03:00:00Z", device_id: null },
  ];
  const groups = groupByDay(events, NY);
  assert.deepEqual(groups.map((g) => [g.day, g.events.length]), [["Tue 8 Dec", 2], ["Mon 7 Dec", 1]]);
  const reminders = new Map([["rem-1", "Meds"]]);
  const devices = new Map([["rl-a1b2c3d4e5f6", "Desk light"]]);
  assert.deepEqual(describeEvent(events[0], reminders, devices, NY), {
    name: "Meds",
    text: "Confirmed by Desk light",
    time: "07:12",
  });
  assert.equal(describeEvent(events[2], reminders, devices, NY).name, "Deleted reminder");
});

test("devices: pending first, readable last seen", () => {
  const sorted = sortDevices([
    { id: "app-1", name: "Phone", status: "approved" },
    { id: "rl-1", name: null, status: "pending" },
    { id: "rl-2", name: "Desk light", status: "approved" },
  ]);
  assert.deepEqual(sorted.map((d) => d.id), ["rl-1", "rl-2", "app-1"]);
  assert.equal(lastSeen(null), "Never seen");
  assert.equal(lastSeen("2026-12-08T12:00:00Z", morning, NY), "Seen 07:00");
  assert.equal(lastSeen("2026-12-07T12:00:00Z", morning, NY), "Seen Mon 7 Dec, 07:00");
});

test("query strings skip empty filters", () => {
  assert.equal(query({ reminder_id: "", type: "missed", limit: 50 }), "?type=missed&limit=50");
  assert.equal(query({}), "");
});
