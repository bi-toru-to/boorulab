// The app's notices ("Copied.", "Save to …: finished."), and where they stand: at the window's
// bottom right, unless a dialog is open and has a control there. Its main button often is, and
// a notice stays for 4 seconds or more, taking the clicks meant for what is under it.
//
// The place is looked at again while a notice is up: the dialog may open, scroll, be
// resized or get its buttons after the notice came.

import { h } from "./dom.js";
import { t } from "./i18n.js";
import { hideTooltip } from "./tooltip.js";

/** The places, in the order they are tried (see `.toasts` in app.css). The last two are over
 * the dialog's title and end before its close button. In the last, for when the notices are
 * free nowhere, they are no higher than the title: one line, side by side. */
export const PLACES = ["bottom-right", "bottom-left", "top-left", "top-line"];
const LINE = PLACES[PLACES.length - 1];

/** What a dialog has that takes a click. */
const CONTROL = "button, input, select, textarea, label, summary, a[href], video[controls], [role=option]"; // i18n: code
const STEP = 12; // Pixels between the points looked at: less than the smallest control, a tick box.
const AGAIN = 200; // Milliseconds between two looks.
const HELD = 1000; // And between two tries to go, while the mouse or the keyboard is on the notice.
const GAP = 8; // Pixels between the notices over a title and that dialog's close button.

/** The place to stand: `now` while that is free, so that a notice moves only when it has
 * to; else the first that is free; else the last, as the title matters least. A notice
 * leaves the last for any other that is free, as it may be cut short there.
 * `free(place)` says whether a notice there covers no control. */
export function noticePlace(now, free) {
  if (now !== LINE && free(now)) return now;
  return PLACES.find((place) => place !== now && place !== LINE && free(place)) ?? LINE;
}

/** The points looked at from one edge to the other, both included. */
function points(from, to) {
  const out = [];
  for (let at = from + 1; at < to - 1; at += STEP) out.push(at);
  return [...out, to - 1];
}

/** Whether the notices in `box` stand on none of `dialog`'s controls, by asking the page what
 * is under them: what is scrolled out of sight is not in the way. */
function clearOf(box, dialog) {
  const { left, top, right, bottom } = box.getBoundingClientRect();
  for (const x of points(left, right)) {
    for (const y of points(top, bottom)) {
      const under = document.elementsFromPoint(x, y).find((el) => !box.contains(el));
      const control = under?.closest(CONTROL);
      if (control && dialog.contains(control)) return false;
    }
  }
  return true;
}

/** A notice cut short says the whole of it when pointed at. */
function tellWhole(box) {
  for (const item of box.children) {
    const text = item.firstElementChild;
    if (box.dataset.place === LINE && text.scrollWidth > text.clientWidth) item.dataset.tip = text.textContent;
    else delete item.dataset.tip;
  }
}

/** Put the notices in `box` at `place`. Over a title they end before the dialog's close button
 * wherever that is: app.css reckons with a dialog 420 pixels wide or more, and one narrowed by
 * hand has its button further left. */
function stand(box, place, dialog) {
  box.dataset.place = place;
  box.style.removeProperty("max-width");
  const close = place.startsWith("top") && dialog?.querySelector(".dialog-close"); // i18n: code
  if (!close) return;
  const x = close.getBoundingClientRect(), at = box.getBoundingClientRect();
  if (at.right > x.left - GAP && at.left < x.left - GAP && at.bottom > x.top && at.top < x.bottom) {
    box.style.setProperty("max-width", `${Math.floor(x.left - GAP - at.left)}px`);
  }
}

/** Put the notices in `box` where they belong now. */
export function placeNotices(box) {
  const dialogs = document.querySelectorAll(".scrim"); // i18n: code
  const dialog = dialogs[dialogs.length - 1]; // The page behind it, and one it was opened from, take no clicks.
  const now = box.dataset.place || PLACES[0];
  const place = dialog
    ? noticePlace(now, (at) => { stand(box, at, dialog); return clearOf(box, dialog); })
    : PLACES[0];
  stand(box, place, dialog);
  tellWhole(box);
}

let timer = null;

/** Keep the notices in `box` clear of a dialog's controls until the last one is gone. */
export function watchNotices(box) {
  placeNotices(box);
  timer ??= setInterval(() => {
    if (box.childElementCount) { placeNotices(box); return; }
    clearInterval(timer);
    timer = null;
    delete box.dataset.place; // The next one starts at the first place again.
  }, AGAIN);
}

/** What had the keyboard before it came to the notices, which have it back when one closes. */
let cameFrom = null;

/** Show a notice; what it takes and gives is told at `App.toast`. */
export function showNotice(message, kind, action) {
  const box = document.getElementById("toasts");
  const close = () => {
    // Its own tooltip, or its button's, which nothing else would take away.
    if ([item, ...item.children].some((el) => el.hasAttribute("aria-describedby"))) hideTooltip();
    const keyboard = item.matches(":focus-within") && document.activeElement.matches(":focus-visible");
    if (item.isConnected) action?.gone?.();
    item.remove();
    if (keyboard && cameFrom?.isConnected) cameFrom.focus({ preventScroll: true });
  };
  // The kind is an attribute, not a class: classes such as .ok colour text elsewhere.
  const item = h("div.toast", { role: kind === "error" ? "alert" : "status", dataset: { kind },
    onfocusin: (event) => { if (!box.contains(event.relatedTarget)) cameFrom = event.relatedTarget; } },
  h("span.toast-text", message));
  if (action) {
    item.append(" ", h("button.toast-action", { type: "button",
      onmousedown: (event) => event.preventDefault(), // As the ×: a click takes the keyboard from nothing.
      onclick: () => { close(); action.run(); } }, action.label));
  }
  item.append(h("button.toast-close", { type: "button", "aria-label": t("Close"), "data-tip": t("Close"),
    dataset: { helpExempt: "" }, // As a dialog's: in help mode it closes too.
    onmousedown: (event) => event.preventDefault(), // A click on it leaves what is being typed in alone.
    onclick: close }, "×"));
  box.append(item);
  watchNotices(box);
  // Not from under the pointer: a click meant for its button would be on what is below.
  const due = () => {
    if (item.matches(":hover, :focus-within")) setTimeout(due, HELD); // i18n: code
    else close();
  };
  // Long enough to read: at least 4 s, longer for a longer message (checklist 2.10.3).
  const reading = typeof message === "string" ? message.length * 70 : 0;
  setTimeout(due, Math.max(kind === "error" || action ? 9000 : 4000, reading));
  return { close };
}
