// The overflow (⋮) menu. Items are { label, onSelect } and are asked for each
// time the menu opens, so the active view can contribute its own.
export function mountMenu(menu, { button, getItems }) {
  function setOpen(open) {
    menu.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
  }

  function close() {
    setOpen(false);
  }

  function open() {
    menu.textContent = "";
    for (const item of getItems()) {
      const entry = menu.ownerDocument.createElement("button");
      entry.className = "app__menu-item";
      entry.type = "button";
      entry.textContent = item.label;
      entry.addEventListener("click", () => {
        close();
        item.onSelect();
      });
      menu.appendChild(entry);
    }
    setOpen(true);
  }

  button.addEventListener("click", () => {
    if (menu.hidden) {
      open();
    } else {
      close();
    }
  });
  menu.ownerDocument.addEventListener("click", (event) => {
    if (!menu.contains(event.target) && !button.contains(event.target)) {
      close();
    }
  });

  return { close };
}
