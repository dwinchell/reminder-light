import { closeOverlay, openOverlay } from "../overlay.js";

// What to tell the person when sign-in fails. Pure, for tests.
export function loginErrorText(error) {
  if (error.status === 401) {
    return "Wrong password.";
  }
  if (error.status === 429) {
    return "Too many wrong passwords. Wait a few minutes and try again.";
  }
  if (error.status === 0) {
    return "Can't reach the server. Check your connection.";
  }
  return error.message;
}

// The sign-in sheet. `root` is the overlay element; `signIn(password, name)`
// registers this browser as a device and rejects with an ApiError on failure.
export function mountLogin(root, { signIn }) {
  const form = root.querySelector("form");
  const password = root.querySelector('[name="password"]');
  const deviceName = root.querySelector('[name="device-name"]');
  const error = root.querySelector("[data-login-error]");
  const submit = root.querySelector('[type="submit"]');

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    submit.disabled = true;
    try {
      await signIn(password.value, deviceName.value.trim());
      password.value = "";
    } catch (err) {
      error.textContent = loginErrorText(err);
      error.hidden = false;
    } finally {
      submit.disabled = false;
    }
  });

  return {
    show() {
      error.hidden = true;
      password.value = "";
      openOverlay(root);
    },
    hide() {
      closeOverlay(root);
    },
    isOpen: () => !root.hidden,
  };
}
