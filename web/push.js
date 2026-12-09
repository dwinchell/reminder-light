// Push notifications for this browser: permission, the browser's push
// subscription, and telling the server about it (docs/api-v2.md, "Push
// notifications"). The service worker (sw.js) shows the notifications.
import { api } from "./api.js";
import { idbDelete, idbGet, idbSet } from "./idb.js";

const KEY = "push"; // { endpoint, key }: what the server was last sent

// on | off | blocked | unsupported | unavailable (server has push turned off)
let state = "off";

export function pushState() {
  return state;
}

export function pushSupported() {
  return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}

// base64url to bytes, for applicationServerKey.
export function keyBytes(base64url) {
  const base64 = base64url.replace(/-/g, "+").replace(/_/g, "/");
  const binary = atob(base64 + "=".repeat((4 - (base64.length % 4)) % 4));
  return Uint8Array.from(binary, (c) => c.charCodeAt(0));
}

async function subscription() {
  const registration = await navigator.serviceWorker.ready;
  return { registration, current: await registration.pushManager.getSubscription() };
}

// Subscribe if needed and make sure the server has this subscription.
async function connect(deviceId) {
  let publicKey;
  try {
    ({ public_key: publicKey } = await api.pushKey());
  } catch (error) {
    if (error.status === 503) {
      return (state = "unavailable");
    }
    throw error;
  }
  const saved = await idbGet(KEY);
  let { registration, current } = await subscription();
  if (current && saved && saved.key !== publicKey) {
    await current.unsubscribe(); // the server's key changed: old subscription is useless
    current = null;
  }
  current ??= await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: keyBytes(publicKey),
  });
  if (saved?.endpoint !== current.endpoint || saved?.key !== publicKey) {
    await api.putPush(deviceId, current.toJSON());
    await idbSet(KEY, { endpoint: current.endpoint, key: publicKey });
  }
  return (state = "on");
}

// On every start: work out the state, and repair the subscription if the
// browser rotated it. Never asks for permission.
export async function syncPush(deviceId) {
  if (!pushSupported()) {
    return (state = "unsupported");
  }
  if (Notification.permission === "denied") {
    return (state = "blocked");
  }
  if (Notification.permission !== "granted" || !(await idbGet(KEY))) {
    return (state = "off");
  }
  try {
    return await connect(deviceId);
  } catch (error) {
    console.warn("Push setup failed:", error);
    return state;
  }
}

// From a tap: ask for permission, then subscribe.
export async function enablePush(deviceId) {
  const permission = await Notification.requestPermission();
  if (permission !== "granted") {
    return (state = permission === "denied" ? "blocked" : "off");
  }
  return connect(deviceId);
}

// Turn off on this browser. `deviceId` null when signing out (the server drops
// the subscription with the device).
export async function disablePush(deviceId) {
  if (pushSupported()) {
    const { current } = await subscription();
    await current?.unsubscribe();
  }
  if (deviceId) {
    await api.deletePush(deviceId);
  }
  await idbDelete(KEY);
  state = pushSupported() && Notification.permission === "denied" ? "blocked" : "off";
  return state;
}
