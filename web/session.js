// This browser's device: its id and token from POST /api/sessions. Signing in
// registers the browser as an `app` device; signing out deletes that device,
// which revokes its token on the server.
import { api, setToken } from "./api.js";
import { idbDelete, idbGet, idbSet } from "./idb.js";

const KEY = "session";
let current = null;

// { deviceId, token, name } or null.
export function getSession() {
  return current;
}

export async function loadSession() {
  current = (await idbGet(KEY)) ?? null;
  setToken(current?.token ?? null);
  return current;
}

export async function signIn(password, name) {
  const { device_id: deviceId, token } = await api.login(password, name);
  current = { deviceId, token, name };
  await idbSet(KEY, current);
  setToken(token);
  return current;
}

export async function signOut() {
  if (current) {
    try {
      await api.deleteDevice(current.deviceId);
    } catch (error) {
      // Already revoked or deleted elsewhere: signing out locally is enough.
      if (![401, 404].includes(error.status)) {
        throw error;
      }
    }
  }
  await forget();
}

// Drop the local session without asking the server (token already revoked).
export async function forget() {
  current = null;
  setToken(null);
  await idbDelete(KEY);
}
