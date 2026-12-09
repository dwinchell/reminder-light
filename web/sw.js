// Service worker: lets the app open with no connection.
//
// App files: network first, so a deploy shows up on the next load, with a
// short timeout and the saved copy as the fallback. /api/ requests always go
// to the network and are never stored: reminder state changes by the minute.
//
// Push: every push means "the firing reminders changed" and has no payload
// (docs/api-v2.md, "Push notifications"). The worker fetches the reminders with
// the session saved in IndexedDB and shows one notification (notify.js).
//
// Bump CACHE when this file's strategy changes. Adding a file to the app means
// adding it to APP_FILES too (a test checks this).

import { idbGet } from "./idb.js";
import { TAG, fallbackNotification, notificationFor } from "./notify.js";

const CACHE = "reminder-light-shell-v2";
const NETWORK_TIMEOUT_MS = 3000;

const APP_FILES = [
  "./",
  "index.html",
  "styles.css",
  "manifest.webmanifest",
  "icons/icon-192.png",
  "icons/icon-512.png",
  "icons/icon-maskable-512.png",
  "api.js",
  "app.js",
  "dom.js",
  "idb.js",
  "notify.js",
  "overlay.js",
  "push.js",
  "session.js",
  "time.js",
  "toast.js",
  "devices/index.js",
  "events/index.js",
  "now/index.js",
  "reminders/form.js",
  "reminders/index.js",
  "shell/connection.js",
  "shell/login.js",
  "shell/menu.js",
  "shell/navigation.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(CACHE);
      await Promise.all(
        APP_FILES.map((file) => cache.add(new Request(file, { cache: "reload" }))),
      );
      await self.skipWaiting();
    })(),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      for (const key of await caches.keys()) {
        if (key !== CACHE) {
          await caches.delete(key);
        }
      }
      await self.clients.claim();
    })(),
  );
});

function withTimeout(promise, ms) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("timeout")), ms);
    promise.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (error) => {
        clearTimeout(timer);
        reject(error);
      },
    );
  });
}

async function networkFirst(request) {
  const cache = await caches.open(CACHE);
  const update = fetch(request).then((response) => {
    if (response.ok) {
      cache.put(request, response.clone());
    }
    return response;
  });
  try {
    return await withTimeout(update, NETWORK_TIMEOUT_MS);
  } catch {
    update.catch(() => {});
    const cached =
      (await cache.match(request, { ignoreSearch: true })) ||
      (request.mode === "navigate" ? await cache.match("index.html") : undefined);
    if (cached) {
      return cached;
    }
    return update; // nothing saved: wait for the network and surface its error
  }
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") {
    return;
  }
  const url = new URL(request.url);
  if (url.origin === self.location.origin && !url.pathname.startsWith("/api/")) {
    event.respondWith(networkFirst(request));
  }
});

async function callApi(method, path, session, body) {
  return fetch(`/api/${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${session.token}`,
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
}

async function shownData() {
  const [shown] = await self.registration.getNotifications({ tag: TAG });
  return shown?.data ?? null;
}

// Tell open windows to reload their view.
async function tellClients() {
  for (const client of await self.clients.matchAll({ type: "window" })) {
    client.postMessage({ type: "reminders-changed" });
  }
}

// Fetch the reminders and show what they say. Always shows a notification:
// Chrome punishes a push that shows none.
async function showCurrent() {
  const session = await idbGet("session").catch(() => null);
  let note = fallbackNotification(session ? 0 : 401);
  if (session) {
    try {
      const response = await callApi("GET", "reminders", session);
      if (response.ok) {
        const { reminders } = await response.json();
        note = notificationFor(reminders, await shownData());
      } else {
        note = fallbackNotification(response.status);
      }
    } catch {
      // keep the fallback
    }
  }
  await self.registration.showNotification(note.title, note.options);
  await tellClients();
}

self.addEventListener("push", (event) => {
  event.waitUntil(showCurrent());
});

async function confirmAll(notification) {
  const session = await idbGet("session").catch(() => null);
  if (session) {
    try {
      const response = await callApi("POST", "confirmations", session, {
        device_id: session.deviceId,
      });
      if (response.ok) {
        // The server's push follows; show the outcome now in case it is slow.
        await showCurrent();
        return;
      }
    } catch {
      // fall through: open the app so the confirm can be done there
    }
  }
  notification.close();
  await openApp();
}

async function openApp() {
  const scope = self.registration.scope;
  for (const client of await self.clients.matchAll({ type: "window", includeUncontrolled: true })) {
    if (client.url.startsWith(scope) && "focus" in client) {
      return client.focus();
    }
  }
  return self.clients.openWindow(scope);
}

self.addEventListener("notificationclick", (event) => {
  const { notification } = event;
  if (event.action === "confirm") {
    event.waitUntil(confirmAll(notification));
    return;
  }
  notification.close();
  event.waitUntil(openApp());
});
