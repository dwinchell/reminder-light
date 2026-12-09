// Composition root. It owns what is app-wide: the sign-in gate, the shell
// (header title, navigation drawer, overflow menu), switching between views,
// and the document-level events that every view cares about. Everything about
// a particular screen lives in that view's own folder.
//
// A view is `mountX(root, ctx)`. It renders into `root`, looks only inside it,
// and returns { title, activate, refresh?, deactivate?, closeSheets?, reset? }.
// Views never import each other or this file.
import { onUnauthorized } from "./api.js";
import { mountDevices } from "./devices/index.js";
import { mountEvents } from "./events/index.js";
import { mountNow } from "./now/index.js";
import { disablePush, pushState, syncPush } from "./push.js";
import { mountReminders } from "./reminders/index.js";
import { forget, getSession, loadSession, signIn, signOut } from "./session.js";
import { mountConnection } from "./shell/connection.js";
import { mountLogin } from "./shell/login.js";
import { mountMenu } from "./shell/menu.js";
import { mountNavigation } from "./shell/navigation.js";
import { showToast } from "./toast.js";

// `nav: false` views are reached from the ⋮ menu, not the drawer.
const viewDefinitions = [
  { id: "now", label: "Now", mount: mountNow },
  { id: "reminders", label: "Reminders", mount: mountReminders },
  { id: "events", label: "Event log", mount: mountEvents },
  { id: "devices", label: "Devices", mount: mountDevices, nav: false },
];

const titleElement = document.getElementById("section-label");
const viewsElement = document.getElementById("views");

const ctx = { toast: showToast };

// Each view gets its own section under <main>, mounted once.
const views = new Map();
for (const definition of viewDefinitions) {
  const root = document.createElement("section");
  root.className = "app__section";
  root.dataset.view = definition.id;
  root.hidden = true;
  viewsElement.appendChild(root);
  views.set(definition.id, { root, api: definition.mount(root, ctx) });
}

const navigation = mountNavigation(document.getElementById("nav-drawer"), {
  toggle: document.getElementById("nav-toggle"),
  items: viewDefinitions.filter((v) => v.nav !== false).map(({ id, label }) => ({ id, label })),
  onSelect: showView,
});

const menu = mountMenu(document.getElementById("overflow-menu"), {
  button: document.getElementById("overflow-button"),
  getItems: () => [
    { label: "Refresh", onSelect: refreshActiveView },
    { label: "Devices", onSelect: () => showView("devices") },
    ...(pushState() === "on" ? [{ label: "Turn off notifications", onSelect: turnOffPush }] : []),
    { label: "Sign out", onSelect: handleSignOut },
  ],
});

mountConnection(document.getElementById("connection"));

if ("serviceWorker" in navigator) {
  // Lets the app open with no connection. A module worker, so it can share
  // code with the app.
  navigator.serviceWorker.register("sw.js", { type: "module" }).catch((error) => {
    console.warn("Offline support unavailable:", error);
  });
  // A push arrived or a notification was confirmed: show the new state.
  navigator.serviceWorker.addEventListener("message", (event) => {
    if (event.data?.type === "reminders-changed" && signedIn) {
      refreshActiveView();
    }
  });
}

const login = mountLogin(document.getElementById("login-sheet"), {
  async signIn(password, name) {
    await signIn(password, name);
    enterApp();
  },
});

let signedIn = false;
let activeId = null;

function activeView() {
  return activeId ? views.get(activeId).api : null;
}

function showView(id) {
  if (!views.has(id) || id === activeId) {
    return;
  }
  activeView()?.deactivate?.();
  activeId = id;
  for (const [viewId, view] of views) {
    const isActive = viewId === id;
    view.root.hidden = !isActive;
    view.root.setAttribute("aria-hidden", String(!isActive));
  }
  const { api } = views.get(id);
  titleElement.textContent = api.title;
  navigation.setCurrent(id);
  api.activate();
}

function refreshActiveView() {
  activeView()?.refresh?.();
}

async function turnOffPush() {
  try {
    await disablePush(getSession().deviceId);
    showToast("Notifications off.");
  } catch (error) {
    if (error.status !== 401) {
      showToast(`Couldn't turn off notifications: ${error.message}`);
    }
  }
  refreshActiveView();
}

// Signing out deletes the device, and the server drops its subscription with
// it; this only cleans up the browser's side.
function dropLocalPush() {
  return disablePush(null).catch((error) => console.warn("Push cleanup failed:", error));
}

async function handleSignOut() {
  try {
    await signOut();
  } catch (error) {
    showToast(
      error.status === 0
        ? "Can't reach the server, so this device can't be removed. Try again when online."
        : `Couldn't sign out: ${error.message}`,
    );
    return;
  }
  await dropLocalPush();
  leaveApp();
}

function enterApp() {
  signedIn = true;
  login.hide();
  showView(viewDefinitions[0].id);
  // Works out the push state and repairs the subscription, then redraws (the
  // Now view shows a banner while notifications are off).
  syncPush(getSession().deviceId).then(() => signedIn && refreshActiveView());
}

function leaveApp() {
  signedIn = false;
  activeView()?.deactivate?.();
  activeId = null;
  for (const { api } of views.values()) {
    api.reset?.();
  }
  menu.close();
  navigation.close();
  login.show();
}

// A 401 on any call: this device was revoked (from another device, or by
// deleting it on the server). Forget the token and ask to sign in again.
onUnauthorized(async () => {
  if (!signedIn) {
    return;
  }
  await forget();
  await dropLocalPush();
  leaveApp();
  showToast("This device was signed out. Sign in again.");
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    menu.close();
    navigation.close();
    activeView()?.closeSheets?.();
  }
});
// Coming back to the app: the light or another phone may have confirmed.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && signedIn) {
    refreshActiveView();
  }
});

loadSession()
  .then((session) => (session ? enterApp() : leaveApp()))
  .catch(() => leaveApp());
