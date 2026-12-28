
import { t } from "./i18n.js";
import { showKey } from "./keymap.js";
// Tooltips for every control, as ComfyUI has them: hover (after a delay) or keyboard
// focus shows one; Escape, leaving or scrolling hides it. The text is either the
// element's data-tip, or -- for data-tip-key="filter:min_score" and the like -- what
// the app's tooltip providers say, which come from the registries' own help. A
// data-tip-kbd attribute adds the shortcut.
//
// Help mode ("?" in the menu bar, Shift+F1) turns every click into a question: the
// thing clicked is not done, its explanation is pinned beside it instead. Escape, or
// "?" again, leaves.

let helpApi = null;
// Help mode's "how to use it" message: it goes when help mode does, not seconds later.
let helpToast = null;

/** Turn help mode on or off. */
export function setHelpMode(app, on) {
  app.helpMode = !!on;
  document.body.classList.toggle("help-mode", app.helpMode);
  helpApi?.hide();
  app.emit("help-mode", app.helpMode);
  helpToast?.close();
  helpToast = on ? app.toast(t("Help mode: click anything to read what it does. Escape leaves."), "info") : null;
}

/** Take the tooltip away, for a list that opens where it stands. */
export function hideTooltip() { helpApi?.hide(); }

const EDGE = 4; // the least between a tooltip and the window's edge; app.css keeps it that much narrower
const GAP = 8; // between it and what it explains
const ROUNDED = 1; // innerWidth is whole: zoomed, a window 333.33 pixels wide says 333

/** Where a tooltip of size `tip` goes for the row at `row` of a list: to the right of the list,
 * to its left, below or above it, the first with room in the window. Under its row, as under a
 * button, it would hide the rows that come next; where the list leaves no room around it, the
 * tooltip is over the rows before its own. */
export function besideList(row, list, tip, { width, height }) {
  const within = (at, size, room) => Math.max(EDGE, Math.min(at, room - size - EDGE));
  const level = within((row.top + row.bottom - tip.height) / 2, tip.height, height);
  const centred = within((row.left + row.right - tip.width) / 2, tip.width, width);
  return [
    { left: list.right + GAP, top: level }, { left: list.left - GAP - tip.width, top: level },
    { left: centred, top: list.bottom + GAP }, { left: centred, top: list.top - GAP - tip.height },
    { left: centred, top: row.top - GAP - tip.height },
  ].find((at) => at.left >= EDGE && at.left + tip.width <= width - EDGE + ROUNDED
    && at.top >= EDGE && at.top + tip.height <= height - EDGE + ROUNDED) ?? { left: centred, top: row.bottom + GAP };
}

/** Where it goes for anything else: under it, or above it at the window's bottom. */
function underneath(r, tip, { width, height }) {
  const below = r.bottom + GAP;
  return { left: Math.min(Math.max(EDGE, r.left + r.width / 2 - tip.width / 2), width - tip.width - EDGE),
    top: Math.max(EDGE, below + tip.height > height - EDGE ? r.top - tip.height - GAP : below) };
}

/** What a row's tooltip must leave in sight: its list, with the control a dropdown's or the
 * search's belongs to, and every menu that is open with its own. Null for what is in no list. */
function listAround(el) {
  const list = el.closest("option, .menu, .suggestions, .menu-list"); // i18n: code
  if (!list) return null;
  const select = list.closest("select"); // i18n: code
  const parts = select ? [select, ...select.options]
    : list.matches(".menu") ? [...document.querySelectorAll(".menu")] // i18n: code
      : list.matches(".suggestions") ? [list.parentElement, list] // i18n: code
        : [list.closest(".popover") || list]; // i18n: code
  const seen = parts.map((part) => part.getBoundingClientRect()).filter((r) => r.width);
  return { left: Math.min(...seen.map((r) => r.left)), right: Math.max(...seen.map((r) => r.right)),
    top: Math.min(...seen.map((r) => r.top)), bottom: Math.max(...seen.map((r) => r.bottom)) };
}

export function installTooltips(app) {
  const box = document.getElementById("tooltip");
  // Above everything, as a popover is: an open dropdown's list, whose choices have tooltips
  // too, is over anything the page orders by z-index.
  box.popover = "manual"; // i18n: code
  let timer = null;
  let current = null;
  // A control whose own list is open: its tooltip would hide the choices at the top of it.
  const listOpen = "[role=combobox][aria-expanded=true]" // i18n: code
    + (globalThis.CSS?.supports?.("selector(:open)") ? ", select:open" : ""); // i18n: code

  const textFor = (el) => {
    const key = el.dataset.tipKey;
    const text = (key && app.tip(key)) || el.dataset.tip || "";
    return text.trim();
  };

  const hide = () => {
    clearTimeout(timer);
    if (current) current.removeAttribute("aria-describedby");
    current = null;
    box.hidden = true;
    box.hidePopover?.();
  };

  const show = (el, pinned = false) => {
    const text = textFor(el) || (pinned ? t("Nothing to explain here: try a button, a field or a heading.") : "");
    if (!text || !el.isConnected) return;
    if (!pinned && (el.matches(listOpen) || el.querySelector(listOpen))) return;
    box.classList.toggle("is-pinned", pinned);
    box.textContent = text;
    if (el.dataset.tipKbd) {
      const kbd = document.createElement("kbd");
      kbd.textContent = showKey(el.dataset.tipKbd);
      box.append(" ", kbd);
    }
    box.hidden = false;
    box.showPopover?.();
    current = el;
    el.setAttribute("aria-describedby", "tooltip");
    // Measured from the left edge: where it last stood may leave it less width than it takes.
    box.style.setProperty("left", "0px");
    const r = el.getBoundingClientRect();
    const b = box.getBoundingClientRect();
    const list = listAround(el);
    const room = { width: innerWidth, height: innerHeight };
    const at = list ? besideList(r, list, b, room) : underneath(r, b, room);
    box.style.setProperty("top", `${at.top}px`);
    box.style.setProperty("left", `${at.left}px`);
  };

  const schedule = (el, delay) => {
    clearTimeout(timer);
    if (current === el) return;
    hide();
    timer = setTimeout(() => show(el), delay);
  };

  const target = (event) => event.target instanceof Element
    ? event.target.closest("[data-tip], [data-tip-key]") : null; // i18n: code

  // In help mode the note stays pinned until the next click or Escape.
  document.addEventListener("pointerover", (event) => {
    const el = target(event);
    if (el && !app.helpMode) schedule(el, app.settings?.tooltip_delay ?? 450);
  });
  document.addEventListener("pointerout", (event) => {
    const el = target(event);
    if (el && !app.helpMode && !el.contains(event.relatedTarget)) hide();
  });
  document.addEventListener("focusin", (event) => {
    const el = target(event);
    if (el && el.matches(":focus-visible")) schedule(el, 250);
  });
  document.addEventListener("focusout", () => { if (!app.helpMode) hide(); });
  document.addEventListener("pointerdown", () => { if (!app.helpMode) hide(); });
  document.addEventListener("scroll", hide, true);
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    hide();
    // A key that closed something in front, the search's suggestions, leaves help mode on.
    if (app.helpMode && !event.defaultPrevented) {
      setHelpMode(app, false);
      event.preventDefault(); // this Escape left help mode: it is no shortcut's as well
    }
  });
  // In help mode a click explains instead of acting (except on the "?" itself).
  const explain = (event) => {
    if (!app.helpMode || !(event.target instanceof Element)) return;
    if (event.target.closest("[data-help-exempt], .dialog-close")) return; // i18n: code
    event.preventDefault();
    event.stopImmediatePropagation();
    if (event.type !== "click") return;
    const el = event.target.closest("[data-tip], [data-tip-key]") // i18n: code
      || event.target.closest("label, button, .panel, section, [aria-label]"); // i18n: code
    if (el) { hide(); show(el, true); }
  };
  for (const type of ["click", "pointerup", "mousedown", "dblclick", "contextmenu"]) {
    document.addEventListener(type, explain, true);
  }
  helpApi = { hide };
  return { hide };
}
