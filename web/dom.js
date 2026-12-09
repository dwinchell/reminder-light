// Tiny helpers for views. A view renders its markup into the root it was given
// and finds its elements by `data-ref` inside that root, never by global id.

// { name: element } for every [data-ref="name"] under root. Asking for a name
// that is not in the markup throws, so a typo fails loudly at mount time.
export function refs(root) {
  const found = new Map();
  root.querySelectorAll("[data-ref]").forEach((element) => {
    found.set(element.dataset.ref, element);
  });
  return new Proxy(Object.create(null), {
    get(_, name) {
      if (typeof name !== "string") {
        return undefined;
      }
      if (!found.has(name)) {
        throw new Error(`No element with data-ref="${name}" in this view`);
      }
      return found.get(name);
    },
  });
}

// Replace root's contents with trusted, static markup and return its refs.
// Never interpolate stored or user-entered text into `markup`.
export function render(root, markup) {
  root.innerHTML = markup;
  return refs(root);
}
