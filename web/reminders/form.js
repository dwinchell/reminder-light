// The reminder sheet: create, edit and delete one reminder. Pure helpers are
// exported for tests; mountReminderForm wires the sheet in the view's markup.
import { closeOverlay, openOverlay } from "../overlay.js";
import { describeWindow, formatDuration, windowMinutes } from "../time.js";

export const DEFAULT_TIMEZONE = "America/New_York";

// Form values to the fields the API takes, or { error } to show instead.
// On edit, only fields that changed are sent (PATCH).
export function reminderFields(values, original = null) {
  const fields = {
    name: values.name.trim(),
    description: values.description.trim(),
    begin_time: values.begin_time,
    end_time: values.end_time,
    enabled: values.enabled,
    timezone: values.timezone.trim() || DEFAULT_TIMEZONE,
  };
  if (!fields.name) {
    return { error: "Give the reminder a name." };
  }
  if (!fields.begin_time || !fields.end_time) {
    return { error: "Set a start and an end time." };
  }
  if (fields.begin_time === fields.end_time) {
    return { error: "Start and end must differ." };
  }
  if (!original) {
    return { fields };
  }
  const changed = Object.fromEntries(
    Object.entries(fields).filter(([key, value]) => original[key] !== value),
  );
  return { fields: changed };
}

// "2 h, 07:00 to 09:00" under the time inputs.
export function windowHint(begin, end) {
  if (!begin || !end) {
    return "";
  }
  if (begin === end) {
    return "Start and end must differ.";
  }
  return `${formatDuration(windowMinutes(begin, end))}, ${describeWindow(begin, end)}. Every day.`;
}

export const FORM_MARKUP = `
  <div class="overlay" data-ref="sheet" hidden>
    <form class="sheet" data-ref="form" novalidate>
      <h2 class="sheet__title" data-ref="formTitle">New reminder</h2>
      <label class="sheet__field">
        <span class="sheet__label">Name</span>
        <input class="sheet__input" data-ref="name" maxlength="100" required />
      </label>
      <label class="sheet__field">
        <span class="sheet__label">Description</span>
        <textarea class="sheet__input" data-ref="description" maxlength="1000" rows="2"></textarea>
      </label>
      <div class="sheet__row">
        <label class="sheet__field">
          <span class="sheet__label">Starts</span>
          <input class="sheet__input" data-ref="begin" type="time" required />
        </label>
        <label class="sheet__field">
          <span class="sheet__label">Ends</span>
          <input class="sheet__input" data-ref="end" type="time" required />
        </label>
      </div>
      <p class="sheet__text" data-ref="hint"></p>
      <label class="sheet__check">
        <input type="checkbox" data-ref="enabled" />
        <span>On</span>
      </label>
      <details class="sheet__more">
        <summary>More</summary>
        <label class="sheet__field">
          <span class="sheet__label">Time zone</span>
          <input class="sheet__input" data-ref="timezone" />
        </label>
      </details>
      <p class="sheet__error" data-ref="error" role="alert" hidden></p>
      <button class="sheet__option sheet__option--primary" type="submit" data-ref="save">Save</button>
      <button class="sheet__option sheet__option--danger" type="button" data-ref="delete" hidden>Delete</button>
      <button class="sheet__cancel" type="button" data-ref="cancel">Cancel</button>
    </form>
  </div>
`;

// `ref` holds the FORM_MARKUP refs. `onSave(fields, original)` and
// `onDelete(original)` return promises; a rejection is shown in the sheet.
export function mountReminderForm(ref, { onSave, onDelete }) {
  let original = null;
  let deleteArmed = false;

  function showError(message) {
    ref.error.textContent = message;
    ref.error.hidden = !message;
  }

  function updateHint() {
    ref.hint.textContent = windowHint(ref.begin.value, ref.end.value);
  }

  function open(reminder = null) {
    original = reminder;
    deleteArmed = false;
    ref.formTitle.textContent = reminder ? "Edit reminder" : "New reminder";
    ref.name.value = reminder?.name ?? "";
    ref.description.value = reminder?.description ?? "";
    ref.begin.value = reminder?.begin_time ?? "";
    ref.end.value = reminder?.end_time ?? "";
    ref.enabled.checked = reminder?.enabled ?? true;
    ref.timezone.value = reminder?.timezone ?? DEFAULT_TIMEZONE;
    ref.delete.hidden = !reminder;
    ref.delete.textContent = "Delete";
    showError("");
    updateHint();
    openOverlay(ref.sheet);
    ref.name.focus();
  }

  function close() {
    closeOverlay(ref.sheet);
    original = null;
  }

  async function busy(action) {
    ref.save.disabled = ref.delete.disabled = true;
    try {
      await action();
      close();
    } catch (error) {
      showError(error.message);
    } finally {
      ref.save.disabled = ref.delete.disabled = false;
    }
  }

  ref.begin.addEventListener("input", updateHint);
  ref.end.addEventListener("input", updateHint);
  ref.cancel.addEventListener("click", close);
  ref.sheet.addEventListener("click", (event) => {
    if (event.target === ref.sheet) {
      close();
    }
  });

  ref.form.addEventListener("submit", (event) => {
    event.preventDefault();
    const result = reminderFields(
      {
        name: ref.name.value,
        description: ref.description.value,
        begin_time: ref.begin.value,
        end_time: ref.end.value,
        enabled: ref.enabled.checked,
        timezone: ref.timezone.value,
      },
      original,
    );
    if (result.error) {
      showError(result.error);
      return;
    }
    if (original && Object.keys(result.fields).length === 0) {
      close();
      return;
    }
    const reminder = original;
    busy(() => onSave(result.fields, reminder));
  });

  // Two taps instead of a confirm() dialog: the first arms, the second deletes.
  ref.delete.addEventListener("click", () => {
    if (!deleteArmed) {
      deleteArmed = true;
      ref.delete.textContent = "Tap again to delete (its events are kept)";
      return;
    }
    const reminder = original;
    busy(() => onDelete(reminder));
  });

  return { open, close, isOpen: () => !ref.sheet.hidden };
}
