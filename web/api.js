// The only code that calls the server (docs/openapi.yaml). Every call sends
// this device's token. Errors are ApiError with `status` (0 = no network), so
// callers can tell "offline" from "the server said no".

export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

let token = null;
let unauthorizedHandler = () => {};

export function setToken(value) {
  token = value;
}

// Called when a signed-in call gets 401: the device was revoked.
export function onUnauthorized(handler) {
  unauthorizedHandler = handler;
}

export async function request(method, path, body) {
  const headers = {};
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  let response;
  try {
    response = await fetch(`/api/${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError("Can't reach the server", 0);
  }
  let data = null;
  if (response.status !== 204) {
    try {
      data = await response.json();
    } catch {
      data = null;
    }
  }
  if (!response.ok) {
    if (response.status === 401 && token) {
      unauthorizedHandler();
    }
    throw new ApiError(data?.error || `Server error ${response.status}`, response.status);
  }
  return data;
}

// "a=1&b=2" from the filters that are set.
export function query(params) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const api = {
  login: (password, name) => request("POST", "sessions", { password, name }),
  reminders: async () => (await request("GET", "reminders")).reminders,
  createReminder: (fields) => request("POST", "reminders", fields),
  updateReminder: (id, fields) => request("PATCH", `reminders/${encodeURIComponent(id)}`, fields),
  deleteReminder: (id) => request("DELETE", `reminders/${encodeURIComponent(id)}`),
  // Confirms every firing reminder as this device. Replies { confirmed: n }.
  confirm: (deviceId) => request("POST", "confirmations", { device_id: deviceId }),
  events: async (filters = {}) => (await request("GET", `events${query(filters)}`)).events,
  devices: async () => (await request("GET", "devices")).devices,
  approveDevice: (id, name) => request("POST", `devices/${encodeURIComponent(id)}/approve`, { name }),
  deleteDevice: (id) => request("DELETE", `devices/${encodeURIComponent(id)}`),
  pushKey: () => request("GET", "push/key"),
  putPush: (id, subscription) => request("PUT", `devices/${encodeURIComponent(id)}/push`, subscription),
  deletePush: (id) => request("DELETE", `devices/${encodeURIComponent(id)}/push`),
};
