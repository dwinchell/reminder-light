// The Devices view (from the ⋮ menu): lights and apps. Approve or reject a
// pending light; revoke any other device. This device signs out instead.
import { api } from "../api.js";
import { render } from "../dom.js";
import { getSession } from "../session.js";
import { formatClock, formatDay } from "../time.js";

const MARKUP = `
  <p class="sheet__text">A new light shows up here as pending. Approve it to pair it.</p>
  <p class="empty" data-ref="message" hidden></p>
  <ul class="cards" data-ref="list"></ul>
`;

// Text for "last seen". Pure, for tests.
export function lastSeen(iso, now = new Date(), timeZone) {
  if (!iso) {
    return "Never seen";
  }
  const sameDay = formatDay(iso, timeZone) === formatDay(now.toISOString(), timeZone);
  const clock = formatClock(iso, timeZone);
  return sameDay ? `Seen ${clock}` : `Seen ${formatDay(iso, timeZone)}, ${clock}`;
}

// Pending lights first, then by name.
export function sortDevices(devices) {
  return [...devices].sort((a, b) => {
    if ((a.status === "pending") !== (b.status === "pending")) {
      return a.status === "pending" ? -1 : 1;
    }
    return (a.name ?? a.id).localeCompare(b.name ?? b.id);
  });
}

export function mountDevices(root, ctx) {
  const ref = render(root, MARKUP);

  function button(text, className, onClick) {
    const element = document.createElement("button");
    element.type = "button";
    element.className = `button ${className}`;
    element.textContent = text;
    element.addEventListener("click", onClick);
    return element;
  }

  async function act(action, done) {
    try {
      await action();
      ctx.toast(done);
    } catch (error) {
      if (error.status !== 401) {
        ctx.toast(`Couldn't do that: ${error.message}`);
      }
    }
    refresh();
  }

  function row(device) {
    const li = document.createElement("li");
    li.className = "card device";
    const name = document.createElement("strong");
    const mine = device.id === getSession()?.deviceId;
    name.textContent = device.name ?? "New light";
    const meta = document.createElement("span");
    meta.className = "reminder__meta";
    const kind = device.kind === "light" ? "Light" : "App";
    meta.textContent = `${kind} · ${device.id} · ${mine ? "This device" : lastSeen(device.last_seen_at)}`;
    li.append(name, meta);

    const actions = document.createElement("div");
    actions.className = "device__actions";
    if (device.status === "pending") {
      const input = document.createElement("input");
      input.className = "sheet__input";
      input.placeholder = "Name, e.g. Desk light";
      input.maxLength = 100;
      actions.append(
        input,
        button("Approve", "button--primary", () => {
          const chosen = input.value.trim();
          if (!chosen) {
            input.focus();
            return;
          }
          act(() => api.approveDevice(device.id, chosen), `${chosen} approved. It pairs within 10 s.`);
        }),
        button("Reject", "button--danger", () => act(() => api.deleteDevice(device.id), "Light rejected.")),
      );
    } else if (!mine) {
      // Two taps instead of a confirm() dialog.
      const revoke = button("Revoke", "button--danger", () => {
        if (revoke.dataset.armed) {
          act(() => api.deleteDevice(device.id), `${device.name} revoked.`);
        } else {
          revoke.dataset.armed = "1";
          revoke.textContent = "Tap again to revoke";
        }
      });
      actions.append(revoke);
    }
    if (actions.childElementCount) {
      li.append(actions);
    }
    return li;
  }

  async function refresh() {
    try {
      const devices = sortDevices(await api.devices());
      ref.list.textContent = "";
      for (const device of devices) {
        ref.list.appendChild(row(device));
      }
      ref.message.hidden = true;
    } catch (error) {
      if (error.status !== 401) {
        ref.message.hidden = false;
        ref.message.textContent =
          error.status === 0 ? "Can't reach the server." : `Couldn't load devices: ${error.message}`;
      }
    }
  }

  return {
    title: "Devices",
    activate: refresh,
    refresh,
    reset() {
      ref.list.textContent = "";
    },
  };
}
