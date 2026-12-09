// Reminder windows and clock text (pure, for tests). Windows are local HH:MM
// in each reminder's own time zone and may cross midnight (docs/api-v2.md).

const DAY = 24 * 60;

export function toMinutes(hhmm) {
  const [hours, minutes] = hhmm.split(":").map(Number);
  return hours * 60 + minutes;
}

// Window length in minutes; 22:00 to 02:00 is 240.
export function windowMinutes(begin, end) {
  return (toMinutes(end) - toMinutes(begin) + DAY) % DAY;
}

export function crossesMidnight(begin, end) {
  return toMinutes(end) < toMinutes(begin);
}

// Minutes since local midnight in `timeZone` at `now`.
export function minutesNowIn(timeZone, now = new Date()) {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(now);
  const value = (type) => Number(parts.find((part) => part.type === type).value);
  return value("hour") * 60 + value("minute");
}

// Minutes until the reminder's window ends (for a firing reminder).
export function minutesLeft(reminder, now = new Date()) {
  return (toMinutes(reminder.end_time) - minutesNowIn(reminder.timezone, now) + DAY) % DAY;
}

// Minutes until the reminder's window next opens.
export function minutesUntilStart(reminder, now = new Date()) {
  return (toMinutes(reminder.begin_time) - minutesNowIn(reminder.timezone, now) + DAY) % DAY;
}

// The enabled, waiting reminder that opens soonest: { reminder, minutes } or null.
export function nextUp(reminders, now = new Date()) {
  let best = null;
  for (const reminder of reminders) {
    if (!reminder.enabled || reminder.state !== "waiting") {
      continue;
    }
    const minutes = minutesUntilStart(reminder, now);
    if (!best || minutes < best.minutes) {
      best = { reminder, minutes };
    }
  }
  return best;
}

// "42 min", "3 h", "3 h 5 min".
export function formatDuration(minutes) {
  if (minutes < 60) {
    return `${minutes} min`;
  }
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${hours} h ${rest} min` : `${hours} h`;
}

// "07:00 to 09:00" or "22:00 to 02:00, crosses midnight".
export function describeWindow(begin, end) {
  const text = `${begin} to ${end}`;
  return crossesMidnight(begin, end) ? `${text}, crosses midnight` : text;
}

// The aggregate status, by the rules of GET /api/status, from the reminder list.
export function overallStatus(reminders) {
  if (reminders.some((reminder) => reminder.state === "firing")) {
    return "firing";
  }
  if (reminders.some((reminder) => reminder.active && reminder.state === "confirmed")) {
    return "confirmed";
  }
  return "waiting";
}

// Event times (UTC ISO 8601) shown in the device's own time zone.
export function formatClock(iso, timeZone) {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(new Date(iso));
}

// "Tue 8 Dec" heading for a day of events.
export function formatDay(iso, timeZone) {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone,
    weekday: "short",
    day: "numeric",
    month: "short",
  }).format(new Date(iso));
}
