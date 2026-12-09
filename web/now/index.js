// The Now view: one large card with the overall status, the reminders behind
// it, and a Confirm button while anything is firing.
import { api } from "../api.js";
import { render } from "../dom.js";
import { enablePush, pushState } from "../push.js";
import { getSession } from "../session.js";
import {
  describeWindow,
  formatClock,
  formatDuration,
  minutesLeft,
  nextUp,
  overallStatus,
} from "../time.js";

const REFRESH_MS = 30_000;

const MARKUP = `
  <div class="push-banner" data-ref="push" hidden>
    <p class="push-banner__text" data-ref="pushText"></p>
    <button class="push-banner__button" type="button" data-ref="pushButton">Turn on</button>
  </div>
  <div class="status-card" data-ref="card" data-status="loading">
    <p class="status-card__label" data-ref="label">Loading…</p>
    <ul class="status-card__list" data-ref="list"></ul>
    <p class="status-card__note" data-ref="note" hidden></p>
    <button class="status-card__confirm" type="button" data-ref="confirm" hidden>Confirm</button>
    <button class="status-card__retry" type="button" data-ref="retry" hidden>Retry</button>
  </div>
`;

// The banner above the card, by push state (push.js). Null hides it.
export function describePushBanner(state) {
  if (state === "off") {
    return { text: "Get a notification when a reminder is due.", button: "Turn on" };
  }
  if (state === "blocked") {
    return {
      text: "Notifications are blocked. Allow them in the site settings (the lock or ⓘ next to the address, or Android Settings → Apps), then reopen the app.",
      button: null,
    };
  }
  return null; // on, unavailable, unsupported
}

// What the card shows. Pure apart from the clock, for tests.
// `confirmations` maps reminder id to { device, at } for confirmed reminders.
export function describeNow(reminders, { confirmations = new Map(), now = new Date(), timeZone } = {}) {
  const status = overallStatus(reminders);
  if (status === "firing") {
    const firing = reminders.filter((reminder) => reminder.state === "firing");
    return {
      status,
      label: "Due now",
      items: firing.map((reminder) => ({
        title: reminder.name,
        detail: reminder.description,
        meta: `${describeWindow(reminder.begin_time, reminder.end_time)} · ${formatDuration(minutesLeft(reminder, now))} left`,
      })),
      confirm: firing.length > 1 ? `Confirm all (${firing.length})` : "Confirm",
    };
  }
  if (status === "confirmed") {
    const done = reminders.filter((reminder) => reminder.active && reminder.state === "confirmed");
    return {
      status,
      label: "Done",
      items: done.map((reminder) => {
        const by = confirmations.get(reminder.id);
        return {
          title: reminder.name,
          detail: "",
          meta: by
            ? `Confirmed by ${by.device} at ${formatClock(by.at, timeZone)}`
            : describeWindow(reminder.begin_time, reminder.end_time),
        };
      }),
    };
  }
  const next = nextUp(reminders, now);
  let note;
  if (next) {
    note = `Next: ${next.reminder.name} at ${next.reminder.begin_time}, in ${formatDuration(next.minutes)}`;
  } else if (reminders.length === 0) {
    note = "No reminders yet. Add one under Reminders.";
  } else {
    note = "All reminders are off.";
  }
  return { status, label: "Nothing due", items: [], note };
}

// Who confirmed each confirmed reminder, from the latest confirmation events.
async function loadConfirmations(reminders) {
  const wanted = new Set(
    reminders.filter((r) => r.active && r.state === "confirmed").map((r) => r.id),
  );
  const found = new Map();
  if (wanted.size === 0) {
    return found;
  }
  const [events, devices] = await Promise.all([
    api.events({ type: "confirmation", limit: 50 }),
    api.devices(),
  ]);
  const names = new Map(devices.map((device) => [device.id, device.name ?? device.id]));
  for (const event of events) {
    if (wanted.has(event.reminder_id) && !found.has(event.reminder_id)) {
      found.set(event.reminder_id, {
        device: names.get(event.device_id) ?? event.device_id,
        at: event.occurred_at,
      });
    }
  }
  return found;
}

export function mountNow(root, ctx) {
  const ref = render(root, MARKUP);
  let timer = null;
  let loading = null;

  function drawPush() {
    const banner = describePushBanner(pushState());
    ref.push.hidden = !banner;
    ref.pushText.textContent = banner?.text ?? "";
    ref.pushButton.hidden = !banner?.button;
    ref.pushButton.textContent = banner?.button ?? "";
  }

  function draw(view) {
    drawPush();
    ref.card.dataset.status = view.status;
    ref.label.textContent = view.label;
    ref.list.textContent = "";
    for (const item of view.items) {
      const li = document.createElement("li");
      li.className = "status-card__item";
      const title = document.createElement("strong");
      title.textContent = item.title;
      li.appendChild(title);
      for (const [text, className] of [
        [item.detail, "status-card__detail"],
        [item.meta, "status-card__meta"],
      ]) {
        if (text) {
          const line = document.createElement("span");
          line.className = className;
          line.textContent = text;
          li.appendChild(line);
        }
      }
      ref.list.appendChild(li);
    }
    ref.note.hidden = !view.note;
    ref.note.textContent = view.note ?? "";
    ref.confirm.hidden = !view.confirm;
    ref.confirm.textContent = view.confirm ?? "";
    ref.retry.hidden = view.status !== "error";
  }

  async function load() {
    try {
      const reminders = await api.reminders();
      let confirmations = new Map();
      try {
        confirmations = await loadConfirmations(reminders);
      } catch {
        // Who confirmed is a nicety; the card is right without it.
      }
      draw(describeNow(reminders, { confirmations }));
    } catch (error) {
      if (error.status === 401) {
        return; // app.js signs the device out
      }
      draw({
        status: "error",
        label: error.status === 0 ? "Can't reach the server" : "Server problem",
        items: [],
        note: error.status === 0 ? "Showing nothing until the connection is back." : error.message,
      });
    }
  }

  // One load at a time; a refresh during a load waits for it.
  function refresh() {
    loading ??= load().finally(() => {
      loading = null;
    });
    return loading;
  }

  ref.confirm.addEventListener("click", async () => {
    ref.confirm.disabled = true;
    try {
      const { confirmed } = await api.confirm(getSession().deviceId);
      ctx.toast(confirmed === 1 ? "Confirmed." : confirmed ? `Confirmed ${confirmed} reminders.` : "Nothing was due any more.");
    } catch (error) {
      if (error.status !== 401) {
        ctx.toast(error.status === 0 ? "Can't reach the server. Try again." : `Couldn't confirm: ${error.message}`);
      }
    } finally {
      ref.confirm.disabled = false;
      refresh();
    }
  });
  ref.retry.addEventListener("click", refresh);
  ref.pushButton.addEventListener("click", async () => {
    ref.pushButton.disabled = true;
    try {
      const state = await enablePush(getSession().deviceId);
      if (state === "on") {
        ctx.toast("Notifications on.");
      } else if (state === "unavailable") {
        ctx.toast("The server has notifications turned off.");
      }
    } catch (error) {
      if (error.status !== 401) {
        ctx.toast(`Couldn't turn on notifications: ${error.message}`);
      }
    } finally {
      ref.pushButton.disabled = false;
      drawPush();
    }
  });

  return {
    title: "Now",
    activate() {
      refresh();
      timer = setInterval(refresh, REFRESH_MS);
    },
    deactivate() {
      clearInterval(timer);
      timer = null;
    },
    refresh,
    reset() {
      clearInterval(timer);
      timer = null;
      draw({ status: "loading", label: "Loading…", items: [] });
    },
  };
}
