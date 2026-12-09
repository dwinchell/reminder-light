// The Event log view: activations, confirmations and misses, newest first,
// grouped by local day, with filters for reminder and type.
import { api } from "../api.js";
import { render } from "../dom.js";
import { formatClock, formatDay } from "../time.js";

const PAGE = 50;
const MAX = 500; // the API's largest limit

export const TYPE_TEXT = {
  activation: "Due",
  confirmation: "Confirmed",
  missed: "Missed",
};

const MARKUP = `
  <div class="filters">
    <label class="filters__field">
      <span class="sheet__label">Reminder</span>
      <select class="sheet__input" data-ref="reminder"><option value="">All</option></select>
    </label>
    <label class="filters__field">
      <span class="sheet__label">Type</span>
      <select class="sheet__input" data-ref="type">
        <option value="">All</option>
        <option value="activation">Due</option>
        <option value="confirmation">Confirmed</option>
        <option value="missed">Missed</option>
      </select>
    </label>
  </div>
  <p class="empty" data-ref="message" hidden></p>
  <div data-ref="days"></div>
  <button class="button" type="button" data-ref="more" hidden>Load more</button>
`;

// Events grouped by local day, keeping order: [{ day, events }].
export function groupByDay(events, timeZone) {
  const groups = [];
  for (const event of events) {
    const day = formatDay(event.occurred_at, timeZone);
    if (groups.at(-1)?.day !== day) {
      groups.push({ day, events: [] });
    }
    groups.at(-1).events.push(event);
  }
  return groups;
}

// One row's text. `reminders` and `devices` map ids to names.
export function describeEvent(event, reminders, devices, timeZone) {
  const name = reminders.get(event.reminder_id) ?? "Deleted reminder";
  const time = formatClock(event.occurred_at, timeZone);
  const by =
    event.type === "confirmation" && event.device_id
      ? ` by ${devices.get(event.device_id) ?? event.device_id}`
      : "";
  return { name, text: `${TYPE_TEXT[event.type] ?? event.type}${by}`, time };
}

export function mountEvents(root) {
  const ref = render(root, MARKUP);
  // Paging grows `limit` rather than using `until`, which can skip events that
  // share a timestamp. Up to the API's 500.
  let limit = PAGE;
  let reminderNames = new Map();
  let deviceNames = new Map();

  function draw(events) {
    ref.days.textContent = "";
    for (const group of groupByDay(events)) {
      const heading = document.createElement("h3");
      heading.className = "day";
      heading.textContent = group.day;
      const list = document.createElement("ul");
      list.className = "cards";
      for (const event of group.events) {
        const view = describeEvent(event, reminderNames, deviceNames);
        const li = document.createElement("li");
        li.className = "card event";
        li.dataset.type = event.type;
        const time = document.createElement("span");
        time.className = "event__time";
        time.textContent = view.time;
        const name = document.createElement("strong");
        name.textContent = view.name;
        const text = document.createElement("span");
        text.className = "event__type";
        text.textContent = view.text;
        li.append(time, name, text);
        list.appendChild(li);
      }
      ref.days.append(heading, list);
    }
    ref.message.hidden = events.length > 0;
    ref.message.textContent = "No events yet.";
    ref.more.hidden = events.length < limit || limit >= MAX;
  }

  function fillReminderFilter(reminders) {
    const chosen = ref.reminder.value;
    ref.reminder.length = 1;
    for (const reminder of reminders) {
      const option = document.createElement("option");
      option.value = reminder.id;
      option.textContent = reminder.name;
      ref.reminder.appendChild(option);
    }
    ref.reminder.value = reminders.some((r) => r.id === chosen) ? chosen : "";
  }

  async function refresh() {
    try {
      const [reminders, devices] = await Promise.all([api.reminders(), api.devices()]);
      reminderNames = new Map(reminders.map((r) => [r.id, r.name]));
      deviceNames = new Map(devices.map((d) => [d.id, d.name ?? d.id]));
      fillReminderFilter(reminders);
      const events = await api.events({
        reminder_id: ref.reminder.value,
        type: ref.type.value,
        limit,
      });
      draw(events);
    } catch (error) {
      if (error.status !== 401) {
        ref.message.hidden = false;
        ref.message.textContent =
          error.status === 0 ? "Can't reach the server." : `Couldn't load events: ${error.message}`;
      }
    }
  }

  function restart() {
    limit = PAGE;
    refresh();
  }

  ref.reminder.addEventListener("change", restart);
  ref.type.addEventListener("change", restart);
  ref.more.addEventListener("click", () => {
    limit = Math.min(limit + PAGE, MAX);
    refresh();
  });

  return {
    title: "Event log",
    activate: restart,
    refresh,
    reset() {
      ref.reminder.value = "";
      ref.type.value = "";
      limit = PAGE;
      draw([]);
    },
  };
}
