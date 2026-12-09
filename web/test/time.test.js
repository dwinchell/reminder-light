import assert from "node:assert/strict";
import { test } from "node:test";
import {
  crossesMidnight,
  describeWindow,
  formatClock,
  formatDay,
  formatDuration,
  minutesLeft,
  minutesNowIn,
  minutesUntilStart,
  nextUp,
  overallStatus,
  windowMinutes,
} from "../time.js";

const NY = "America/New_York";
// 2026-12-08 07:18 in New York (UTC-5).
const morning = new Date("2026-12-08T12:18:00Z");

function reminder(fields) {
  return {
    id: "rem-00000001",
    name: "Meds",
    description: "",
    enabled: true,
    begin_time: "07:00",
    end_time: "09:00",
    timezone: NY,
    active: false,
    state: "waiting",
    ...fields,
  };
}

test("window length and midnight crossing", () => {
  assert.equal(windowMinutes("07:00", "09:00"), 120);
  assert.equal(windowMinutes("22:00", "02:00"), 240);
  assert.equal(crossesMidnight("22:00", "02:00"), true);
  assert.equal(crossesMidnight("07:00", "09:00"), false);
  assert.equal(describeWindow("22:00", "02:00"), "22:00 to 02:00, crosses midnight");
  assert.equal(describeWindow("07:00", "09:00"), "07:00 to 09:00");
});

test("local minutes use the reminder's time zone", () => {
  assert.equal(minutesNowIn(NY, morning), 7 * 60 + 18);
  assert.equal(minutesNowIn("UTC", morning), 12 * 60 + 18);
  // Summer time: 2026-07-01 11:00 UTC is 07:00 in New York (UTC-4).
  assert.equal(minutesNowIn(NY, new Date("2026-07-01T11:00:00Z")), 7 * 60);
});

test("time left and time to start, across midnight", () => {
  assert.equal(minutesLeft(reminder({ state: "firing" }), morning), 102);
  const late = reminder({ begin_time: "22:00", end_time: "02:00" });
  // 23:30 in New York.
  const night = new Date("2026-12-09T04:30:00Z");
  assert.equal(minutesLeft(late, night), 150);
  assert.equal(minutesUntilStart(late, morning), 14 * 60 + 42);
});

test("next up skips disabled and non-waiting reminders", () => {
  const evening = reminder({ id: "rem-2", name: "Evening", begin_time: "21:00", end_time: "22:00" });
  const noon = reminder({ id: "rem-3", name: "Noon", begin_time: "12:00", end_time: "13:00", enabled: false });
  const firing = reminder({ id: "rem-4", state: "firing", active: true });
  const next = nextUp([evening, noon, firing], morning);
  assert.equal(next.reminder.name, "Evening");
  assert.equal(next.minutes, 13 * 60 + 42);
  assert.equal(nextUp([noon], morning), null);
});

test("overall status follows the API's rules", () => {
  assert.equal(overallStatus([]), "waiting");
  assert.equal(overallStatus([reminder({ state: "confirmed", active: true })]), "confirmed");
  assert.equal(
    overallStatus([reminder({ state: "confirmed", active: true }), reminder({ state: "firing", active: true })]),
    "firing",
  );
});

test("durations and event times read naturally", () => {
  assert.equal(formatDuration(42), "42 min");
  assert.equal(formatDuration(180), "3 h");
  assert.equal(formatDuration(185), "3 h 5 min");
  assert.equal(formatClock("2026-12-08T12:05:00Z", NY), "07:05");
  assert.equal(formatDay("2026-12-08T12:05:00Z", NY), "Tue 8 Dec");
});
