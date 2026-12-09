// The navigation drawer: one button per view. `items` are { id, label };
// `onSelect(id)` is called when one is chosen.
export function mountNavigation(drawer, { toggle, items, onSelect }) {
  const list = drawer.querySelector("[data-nav-items]");
  const buttons = new Map();

  function open() {
    drawer.hidden = false;
    toggle.setAttribute("aria-expanded", "true");
  }

  function close() {
    drawer.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
  }

  for (const item of items) {
    const button = drawer.ownerDocument.createElement("button");
    button.className = "nav-drawer__item";
    button.type = "button";
    button.textContent = item.label;
    button.addEventListener("click", () => {
      close();
      onSelect(item.id);
    });
    buttons.set(item.id, button);
    list.appendChild(button);
  }

  toggle.addEventListener("click", open);
  drawer.addEventListener("click", (event) => {
    if (event.target.matches("[data-drawer-close]")) {
      close();
    }
  });

  return {
    close,
    setCurrent(id) {
      buttons.forEach((button, buttonId) => {
        button.setAttribute("aria-current", buttonId === id ? "page" : "false");
      });
    },
  };
}
