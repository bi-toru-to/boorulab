// Modal dialogs: centred over a darkened page; the X, Escape or a click on the
// darkened area closes them, and focus returns to what opened them. Used for the
// expanded search, an enlarged post, saving, settings and help.
//
// Each can be resized as a layout's panels are: by its right and bottom edges and its
// corner (whose arrow keys work too), never below MIN_W x MIN_H nor past the window.
// The size it is left at is kept under its `id` (else its title) and used the next
// time it opens; a double-click on an edge or the corner gives back its own size.

import { h } from "./dom.js";

import { t } from "./i18n.js";
const stack = [];
const scrims = new WeakMap(); // Of each dialog open, the darkened area it is in.

/** The page, and a dialog under another, take no keys while one is open over them, as they take
 * no clicks. The Tab key is led round below only from the dialog's ends: after a click on plain
 * words, the dialog's title or a notice's, the browser goes on from there, and backwards that
 * was into the page behind. */
function setBehind() {
  const page = document.getElementById("app");
  if (page) page.inert = stack.length > 0;
  stack.forEach((handle, index) => { scrims.get(handle).inert = index < stack.length - 1; });
  setStops();
}

/** Two stops for the Tab key while a dialog is open, one before the notices and one after the
 * dialogs. With nothing focused, after a click on a title, a notice's words or its Undo, the
 * browser goes on from the place clicked; with the page behind inert, there was nothing before
 * the first notice or after the last dialog, and the key took the keyboard out of the page, to
 * the browser's own bar. A stop passes it on round the dialog and the notices instead. */
let stops = null;
function setStops() {
  if (!stack.length) { stops?.forEach((stop) => stop.remove()); return; }
  stops ??= [0, 1].map(() => h("div.tab-stop", { tabindex: "0", onfocus: goRound }));
  document.getElementById("toasts")?.before(stops[0]);
  document.body.append(stops[1]); // After a dialog opened since.
}

/** Where a stop passes the keyboard on: going back, to the top dialog's last control, as after
 * the first notice; going on, to the first notice's, or round to the dialog's first. */
function goRound(event) {
  const top = stack[stack.length - 1];
  if (!top) return;
  const own = focusable(top.box), notices = focusable(document.getElementById("toasts"));
  // From the place clicked nothing had the keyboard; from a control, it was before or after the stop.
  const from = event.relatedTarget;
  const back = from ? !!(event.target.compareDocumentPosition(from) & AFTER) : event.target === stops[0];
  (back ? own.at(-1) ?? notices.at(-1) : notices[0] ?? own[0])?.focus({ preventScroll: true });
}
const AFTER = 4; // Node.DOCUMENT_POSITION_FOLLOWING

/** The smallest a dialog is made by hand, in pixels. */
export const MIN_W = 320;
export const MIN_H = 200;
const MARGIN = 8;

/** Where the sizes dialogs were left at are kept: {get(key) -> {w, h} | null,
 * set(key, {w, h} | null)}; none, and they last until the page reloads. */
let sizes = (() => {
  const kept = new Map();
  return { get: (key) => kept.get(key) || null, set: (key, size) => (size ? kept.set(key, size) : kept.delete(key)) };
})();
export function keepDialogSizes(store) { sizes = store; }

const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

/** Give `box` a size: within the minimum, and the window's room to the right of and below
 * where it is pinned. Centred, it may take the whole window. */
function applySize(box, { w, h: height }, { left = MARGIN, top = MARGIN } = {}) {
  box.style.setProperty("max-width", `calc(100vw - ${left + MARGIN}px)`); // i18n: code
  box.style.setProperty("max-height", `calc(100vh - ${top + MARGIN}px)`); // i18n: code
  if (w) box.style.setProperty("width", `${Math.round(Math.max(MIN_W, w))}px`);
  if (height) box.style.setProperty("height", `${Math.round(Math.max(MIN_H, height))}px`);
}

/** The right edge, the bottom edge and the corner that resize `box`. */
function grips(box, key, initial) {
  const place = () => {
    // Pinned where it is, so the edge dragged follows the pointer rather than both
    // sides moving from the centre.
    const r = box.getBoundingClientRect();
    Object.assign(box.style, { position: "fixed", left: `${r.left}px`, top: `${r.top}px`, margin: "0" });
    // The width too, or one that never had a width given would take all the room there is.
    // Its height stays its content's until that is dragged.
    applySize(box, { w: r.width }, r);
    return r;
  };
  const resize = (w, height) => {
    const r = box.getBoundingClientRect();
    applySize(box, {
      w: w == null ? null : clamp(w, MIN_W, innerWidth - r.left - MARGIN),
      h: height == null ? null : clamp(height, MIN_H, innerHeight - r.top - MARGIN),
    }, r);
  };
  const keep = () => {
    const r = box.getBoundingClientRect();
    sizes.set(key, { w: Math.round(r.width), h: Math.round(r.height) });
  };
  const reset = () => {
    sizes.set(key, null);
    for (const p of ["width", "height", "max-width", "max-height", "position", "left", "top", "margin"]) box.style.removeProperty(p);
    if (initial) applySize(box, initial);
  };
  const grip = (edge) => {
    const el = h(`div.dialog-grip.grip-${edge}`, { "aria-hidden": edge === "se" ? undefined : "true" });
    el.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      const r = place();
      const x0 = event.clientX;
      const y0 = event.clientY;
      document.body.classList.add(`is-resizing-${edge}`);
      const move = (e) => resize(edge === "s" ? null : r.width + e.clientX - x0, edge === "e" ? null : r.height + e.clientY - y0);
      const up = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
        document.body.classList.remove(`is-resizing-${edge}`);
        keep();
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
    });
    el.addEventListener("dblclick", reset);
    return el;
  };
  const corner = grip("se");
  Object.assign(corner, { tabIndex: 0 });
  corner.setAttribute("role", "separator");
  corner.setAttribute("aria-label", t("Resize the dialog"));
  corner.dataset.tip = t("Drag to resize, or use the arrow keys. Double-click for the size it came with.");
  corner.addEventListener("keydown", (event) => {
    const step = { ArrowRight: [24, 0], ArrowLeft: [-24, 0], ArrowDown: [0, 24], ArrowUp: [0, -24] }[event.key];
    if (!step) return;
    event.preventDefault();
    const r = place();
    resize(r.width + step[0], r.height + step[1]);
    keep();
  });
  return [grip("e"), grip("s"), corner];
}

/** What the Tab key stops at in `root`. Not what is in a closed <details>, which has a place in
 * the layout and takes no keys: the dialog's last stop was one of those in a narrow window, where
 * its edges are gone, and the key went on past it. */
function focusable(root) {
  if (!root) return [];
  return [...root.querySelectorAll("button, input, select, textarea, a[href], summary, [tabindex]")] // i18n: code
    .filter((el) => !el.disabled && !(el.tabIndex < 0)
      && (el.checkVisibility ? el.checkVisibility({ visibilityProperty: true }) : el.offsetParent !== null));
}

/**
 * @param {{title: string, body: Node, size?: "s"|"m"|"l"|"full", width?: number,
 *          id?: string, onClose?: () => void, actions?: Node[]}} spec
 *   `width` is the width it opens at, in pixels, until it is resized; `id` is what its
 *   size is kept under (by default its title).
 * @returns {{close: () => void, box: HTMLElement}}
 */
export function openDialog({ title, body, size = "m", width, id, onClose, actions = [] }) {
  const opener = document.activeElement;
  const key = id || title;
  // A window made smaller lets the dialog come back to the centre, at the size it has.
  const onResize = () => {
    if (!box.style.position) return;
    for (const p of ["position", "left", "top", "margin"]) box.style.removeProperty(p);
    applySize(box, {});
  };
  const close = () => {
    const index = stack.indexOf(handle);
    if (index < 0) return;
    stack.splice(index, 1);
    scrim.remove();
    setBehind(); // Before the opener has the keyboard again: it may be in the page.
    document.removeEventListener("keydown", onKey);
    window.removeEventListener("resize", onResize);
    try { onClose?.(); } catch (err) { console.error(err); }
    if (opener?.isConnected) opener.focus({ preventScroll: true });
  };
  const closeButton = h("button.icon-button.dialog-close", { type: "button", "aria-label": t("Close"),
    "data-tip": t("Close (Esc)"), onclick: close }, "×");
  const titleId = `dialog-title-${stack.length}`;
  const box = h(`div.dialog.dialog-${size}`, { role: "dialog", "aria-modal": "true",
    "aria-labelledby": titleId },
  h("header.dialog-head", h("h2.dialog-title", { id: titleId }, title), closeButton),
  h("div.dialog-body", body),
  actions.length ? h("footer.dialog-actions", actions) : null);
  const initial = width ? { w: Math.min(width, innerWidth - 2 * MARGIN) } : null;
  box.append(...grips(box, key, initial));
  const kept = sizes.get(key);
  if (kept || initial) applySize(box, kept || initial);
  window.addEventListener("resize", onResize);
  const scrim = h("div.scrim", { onpointerdown: (event) => { if (event.target === scrim) close(); } }, box);
  // Asked last, once the key has passed what is open in the dialog: a list of suggestions, a
  // term's editor or a menu takes the Escape that closes it, and the dialog stays.
  const onKey = (event) => {
    if (event.defaultPrevented || stack[stack.length - 1] !== handle) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close();
    } else if (event.key === "Tab") {
      // Keep focus inside the dialog, and the notices over it: their buttons come after its last.
      const parts = [focusable(box), focusable(document.getElementById("toasts"))];
      const order = parts.flat(), step = event.shiftKey ? -1 : 1;
      // The browser goes from one to the next by itself, but for the ends of the two.
      if (!parts.some((part) => part.length && document.activeElement === part.at(event.shiftKey ? 0 : -1))) return;
      event.preventDefault();
      order.at((order.indexOf(document.activeElement) + step) % order.length).focus();
    }
  };
  document.addEventListener("keydown", onKey);
  document.body.append(scrim);
  const handle = { close, box };
  stack.push(handle);
  scrims.set(handle, scrim);
  setBehind();
  (box.querySelector("[autofocus], .dialog-body input, .dialog-body textarea, .dialog-body select, .dialog-body button") // i18n: code
    || closeButton).focus({ preventScroll: true });
  return handle;
}

export function closeAllDialogs() {
  while (stack.length) stack[stack.length - 1].close();
}

/** Ask before something hard to undo; resolves to whether the person confirmed. */
export function confirmDialog({ title, body, confirm = t("Confirm"), cancel = t("Cancel") }) {
  return new Promise((resolve) => {
    let answered = false;
    const answer = (value) => { answered = true; resolve(value); dialog.close(); };
    const dialog = openDialog({ title, size: "s", body: h("p", body),
      onClose: () => { if (!answered) resolve(false); },
      actions: [h("button.button", { type: "button", onclick: () => answer(false) }, cancel),
        h("button.button.primary", { type: "button", onclick: () => answer(true) }, confirm)] });
  });
}
