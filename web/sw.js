// Service worker: lets the app open with no connection.
//
// App files: network first, so a deploy shows up on the next load, with a
// short timeout and the saved copy as the fallback. /api/ requests always go
// to the network and are never stored: reminder state changes by the minute.
//
// Bump CACHE when this file's strategy changes. Adding a file to the app means
// adding it to APP_FILES too (a test checks this).

const CACHE = "reminder-light-shell-v1";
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
  "overlay.js",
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
