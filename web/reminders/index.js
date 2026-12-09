// The Reminders view: every reminder with an on/off switch; tap one to edit,
// + to add. The sheet is in form.js.
import { api } from "../api.js";
import { render } from "../dom.js";
import { describeWindow } from "../time.js";
import { FORM_MARKUP, mountReminderForm } from "./form.js";

const STATE_TEXT = { waiting: "Waiting", firing: "Due", confirmed: "Done" };

const MARKUP = `
  <div class="list-header">
    <p class="list-header__text" data-ref="summary"></p>
    <button class="button button--primary" type="button" data-ref="add">+ New</button>
  </div>
  <p class="empty" data-ref="message" hidden></p>
  <ul class="cards" data-ref="list"></ul>
  ${FORM_MARKUP}
`;

// The chip on a reminder row.
export function stateChip(reminder) {
  if (!reminder.enabled) {
    return { text: "Off", kind: "off" };
  }
  return { text: STATE_TEXT[reminder.state] ?? reminder.state, kind: reminder.state };
}

export function mountReminders(root, ctx) {
  const ref = render(root, MARKUP);
  let reminders = [];

  const form = mountReminderForm(ref, {
    async onSave(fields, original) {
      if (original) {
        await api.updateReminder(original.id, fields);
        ctx.toast("Saved.");
      } else {
        await api.createReminder(fields);
        ctx.toast("Reminder added.");
      }
      await refresh();
    },
    async onDelete(original) {
      await api.deleteReminder(original.id);
      ctx.toast("Reminder deleted.");
      await refresh();
    },
  });

  function row(reminder) {
    const li = document.createElement("li");
    li.className = "card reminder";
    const open = document.createElement("button");
    open.type = "button";
    open.className = "reminder__open";
    const name = document.createElement("strong");
    name.textContent = reminder.name;
    const windowText = document.createElement("span");
    windowText.className = "reminder__meta";
    windowText.textContent = describeWindow(reminder.begin_time, reminder.end_time);
    const chip = document.createElement("span");
    const state = stateChip(reminder);
    chip.className = "chip";
    chip.dataset.kind = state.kind;
    chip.textContent = state.text;
    open.append(name, windowText, chip);
    open.addEventListener("click", () => form.open(reminder));

    const toggle = document.createElement("input");
    toggle.type = "checkbox";
    toggle.className = "switch";
    toggle.checked = reminder.enabled;
    toggle.setAttribute("aria-label", `${reminder.name} on`);
    toggle.addEventListener("change", async () => {
      toggle.disabled = true;
      try {
        await api.updateReminder(reminder.id, { enabled: toggle.checked });
      } catch (error) {
        toggle.checked = !toggle.checked;
        if (error.status !== 401) {
          ctx.toast(`Couldn't save: ${error.message}`);
        }
      } finally {
        toggle.disabled = false;
        refresh();
      }
    });
    li.append(open, toggle);
    return li;
  }

  function draw() {
    ref.list.textContent = "";
    for (const reminder of reminders) {
      ref.list.appendChild(row(reminder));
    }
    const on = reminders.filter((reminder) => reminder.enabled).length;
    ref.summary.textContent = reminders.length ? `${reminders.length} reminders, ${on} on` : "";
    ref.message.hidden = reminders.length > 0;
    ref.message.textContent = "No reminders yet. Tap + New to add one.";
  }

  async function refresh() {
    try {
      reminders = await api.reminders();
      draw();
    } catch (error) {
      if (error.status !== 401) {
        ref.message.hidden = false;
        ref.message.textContent =
          error.status === 0 ? "Can't reach the server." : `Couldn't load reminders: ${error.message}`;
      }
    }
  }

  ref.add.addEventListener("click", () => form.open());

  return {
    title: "Reminders",
    activate: refresh,
    refresh,
    closeSheets: form.close,
    reset() {
      form.close();
      reminders = [];
      draw();
    },
  };
}
