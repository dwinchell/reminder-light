// The strip under the header that says the phone is offline.
export function mountConnection(element) {
  function draw() {
    element.hidden = navigator.onLine;
  }
  window.addEventListener("online", draw);
  window.addEventListener("offline", draw);
  draw();
}
