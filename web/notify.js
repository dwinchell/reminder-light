// What the service worker shows when a push arrives. Pure, for tests.
//
// Every push means "the set of firing reminders changed" and carries no data
// (docs/api-v2.md, "Push notifications"). The worker fetches the reminders and
// shows one notification, always under the same tag so it replaces the last one.

export const TAG = "reminders";
const ICON = "icons/icon-192.png";

// `previous` is the data of the notification on screen, if any:
// { firing: [{ id, name }] }.
export function notificationFor(reminders, previous = null) {
  const firing = reminders.filter((reminder) => reminder.state === "firing");
  if (firing.length > 0) {
    const one = firing.length === 1;
    return {
      title: one ? firing[0].name : `${firing.length} reminders due`,
      options: {
        tag: TAG,
        icon: ICON,
        body: one
          ? firing[0].description || `Due until ${firing[0].end_time}`
          : firing.map((reminder) => reminder.name).join(", "),
        renotify: true,
        requireInteraction: true,
        vibrate: [300, 100, 300],
        actions: [{ action: "confirm", title: one ? "Confirm" : "Confirm all" }],
        data: { firing: firing.map(({ id, name }) => ({ id, name })) },
      },
    };
  }
  // Nothing firing: say, quietly, what became of the reminders shown before.
  const shown = previous?.firing ?? [];
  const outcome = (item) => {
    const now = reminders.find((reminder) => reminder.id === item.id);
    return now?.state === "confirmed" ? "confirmed" : "no longer due";
  };
  let title = "Nothing due";
  let body = "";
  if (shown.length === 1) {
    title = `${shown[0].name} ${outcome(shown[0])}`;
  } else if (shown.length > 1) {
    title = "Reminders updated";
    body = shown.map((item) => `${item.name} ${outcome(item)}`).join(", ");
  }
  return {
    title,
    options: { tag: TAG, icon: ICON, body, silent: true, data: { firing: shown } },
  };
}

// Shown when the reminders could not be fetched.
export function fallbackNotification(status) {
  if (status === 401) {
    return {
      title: "Reminder Light signed out",
      options: { tag: TAG, icon: ICON, body: "Open the app to sign in again." },
    };
  }
  return {
    title: "A reminder may be due",
    options: { tag: TAG, icon: ICON, body: "Open the app to see it.", data: { firing: [] } },
  };
}
