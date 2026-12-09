const toast = document.getElementById("toast");
const toastMessage = document.getElementById("toast-message");
const toastAction = document.getElementById("toast-action");

export function showToast(message, actionLabel, actionCallback) {
  toastMessage.textContent = message;
  if (actionLabel && actionCallback) {
    toastAction.textContent = actionLabel;
    toastAction.hidden = false;
    toastAction.onclick = () => {
      actionCallback();
      toast.hidden = true;
    };
  } else {
    toastAction.hidden = true;
    toastAction.onclick = null;
  }

  toast.hidden = false;
  setTimeout(() => {
    toast.hidden = true;
  }, 4000);
}
