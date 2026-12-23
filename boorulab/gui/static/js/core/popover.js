// One floating box at a time, anchored to the control that opened it: chip editors,
// "+ Filter", menus. Escape or a click outside closes it and focus goes back.

import { h } from "./dom.js";

import { t } from "./i18n.js";
let open = null;

export function closePopover() {
  if (!open) return;
  const { box, anchor, onClose, cleanup } = open;
  open = null;
  cleanup();
  box.remove();
  anchor?.setAttribute?.("aria-expanded", "false");
  onClose?.();
  if (anchor?.isConnected) anchor.focus({ preventScroll: true });
}

/**
 * @param {Element} anchor
 * @param {Node} content
 * @param {{label?: string, onClose?: () => void, width?: string, align?: "start"|"end"}} [options]
 */
export function openPopover(anchor, content, options = {}) {
  closePopover();
  const box = h("div.popover", { role: "dialog", "aria-label": options.label || t("Options") },
    content);
  if (options.width) box.style.setProperty("width", options.width);
  document.body.append(box);
  const place = () => {
    const r = anchor.getBoundingClientRect();
    const b = box.getBoundingClientRect();
    let top = r.bottom + 6;
    if (top + b.height > innerHeight - 8) {
      // Above if it fits there, else wherever it is most visible.
      top = r.top - b.height - 6 >= 8 ? r.top - b.height - 6 : Math.max(8, innerHeight - b.height - 8);
    }
    let left = options.align === "end" ? r.right - b.width : r.left;
    left = Math.min(Math.max(8, left), innerWidth - b.width - 8);
    box.style.setProperty("top", `${top}px`);
    box.style.setProperty("left", `${left}px`);
  };
  place();
  // Content that arrives later (a plan, a list) must not push it off the screen.
  const resize = new ResizeObserver(() => place());
  resize.observe(box);
  const onDown = (event) => {
    if (!box.contains(event.target) && !anchor.contains(event.target)) closePopover();
  };
  const onKey = (event) => {
    if (event.key === "Escape") { event.stopPropagation(); closePopover(); }
  };
  document.addEventListener("pointerdown", onDown, true);
  document.addEventListener("keydown", onKey, true);
  window.addEventListener("resize", place);
  anchor.setAttribute?.("aria-expanded", "true");
  open = {
    box, anchor, onClose: options.onClose,
    cleanup: () => {
      document.removeEventListener("pointerdown", onDown, true);
      document.removeEventListener("keydown", onKey, true);
      window.removeEventListener("resize", place);
      resize.disconnect();
    },
  };
  const first = box.querySelector("input, select, button, [tabindex]"); // i18n: code
  first?.focus({ preventScroll: true });
  return { box, close: closePopover, place };
}
