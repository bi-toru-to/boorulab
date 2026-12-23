// Docks and layouts. The Workbench has docks left and right of the results (and one
// below, for layouts that want it). A layout says which panels sit in which dock, in
// what order, and how wide each dock is.
//
// Panels are mounted once and kept: switching layouts moves them between docks and
// tells each whether it is now shown (`show()`) or hidden (`hide()`), so a switch
// costs no fetching and no rebuilding. A hidden panel does no work; when shown again
// it catches up only if what it shows has changed.
//
// A panel moves by dragging its title onto another dock (or another place in one), or
// from its title's right-click menu; `onArrange` hears the new arrangement so it can
// be kept.

import { h } from "./dom.js";

import { t } from "./i18n.js";
export const DOCKS = ["left", "right", "bottom"];
const MIME = "application/x-boorulab-panel";

function panelChrome(app, spec, docks) {
  const body = h("div.panel-body");
  const toggle = h("button.panel-toggle", { type: "button", "aria-expanded": "true",
    "data-tip": t("{about} Drag the title to move the panel. Right-click it for more.", { about: spec.help || spec.title }) });
  const head = h("header.panel-head", { draggable: "true", dataset: { context: "panel", id: spec.id } }, toggle);
  const section = h("section.panel", { dataset: { panel: spec.id }, "aria-label": spec.title }, head, body);
  toggle.append(h("span.panel-caret", { "aria-hidden": "true" }, "▾"), h("span.panel-title", spec.title));
  const mounted = { section, body, instance: null, collapsed: false };
  toggle.addEventListener("click", () => {
    mounted.collapsed = section.classList.toggle("is-collapsed");
    toggle.setAttribute("aria-expanded", String(!mounted.collapsed));
    if (mounted.collapsed) mounted.instance?.hide?.(); else mounted.instance?.show?.();
  });
  head.addEventListener("dragstart", (event) => {
    event.dataTransfer.setData(MIME, spec.id);
    event.dataTransfer.effectAllowed = "move";
    docks.dragging(spec.id);
  });
  head.addEventListener("dragend", () => docks.dragging(null));
  mounted.instance = app.guard(body, spec.title, () => spec.render(body, app));
  return mounted;
}

export class Docks {
  constructor(app, host, { onArrange } = {}) {
    this.app = app;
    this.host = host; // the element whose classes describe which docks are in use
    this.onArrange = onArrange;
    this.elements = Object.fromEntries(DOCKS.map((dock) => [dock,
      h(`aside.dock.dock-${dock}`, { "aria-label": { left: t("Left panels"), right: t("Right panels"), bottom: t("Bottom panels") }[dock], dataset: { dock } })]));
    this.panels = new Map(); // id -> mounted
    this.layout = null;
    this._dragged = null;
    this._marker = h("div.drop-marker", { "aria-hidden": "true" });
    for (const dock of DOCKS) this._dropZone(dock);
  }

  _mount(id) {
    if (!this.panels.has(id)) this.panels.set(id, panelChrome(this.app, this.app.contrib.panels.get(id), this));
    return this.panels.get(id);
  }

  /** Which panel is in which dock, in order, as shown now. */
  arrangement() {
    return Object.fromEntries(DOCKS.map((dock) => [dock,
      [...this.elements[dock].children].map((c) => c.dataset.panel).filter(Boolean)]));
  }

  apply(layout) {
    this.layout = layout;
    const shown = new Set();
    for (const dock of DOCKS) {
      const ids = (layout.docks?.[dock] || []).filter((id) => this.app.contrib.panels.has(id));
      const element = this.elements[dock];
      const wanted = ids.map((id) => this._mount(id).section);
      // Move rather than rebuild: append in order; what is not wanted here leaves.
      for (const child of [...element.children]) if (!wanted.includes(child)) child.remove();
      wanted.forEach((section) => element.append(section));
      ids.forEach((id) => shown.add(id));
      this.host.classList.toggle(`has-${dock}`, ids.length > 0);
      const size = layout.sizes?.[dock];
      if (size) this.host.style.setProperty(`--dock-${dock}`, `${size}px`);
      else this.host.style.removeProperty(`--dock-${dock}`);
    }
    for (const [id, mounted] of this.panels) {
      const visible = shown.has(id) && !mounted.collapsed;
      try {
        if (visible) mounted.instance.show?.(); else mounted.instance.hide?.();
      } catch (err) { console.error(err); }
    }
    this.host.dataset.layout = layout.id;
    this.app.store.set({ arrangement: this.arrangement() });
    this.app.emit("layout", layout);
  }

  /** Put a panel in a dock at a place (the end by default), or take it out (dock null). */
  move(id, dock, index = null) {
    const docks = this.arrangement();
    for (const d of DOCKS) docks[d] = docks[d].filter((x) => x !== id);
    if (dock) docks[dock].splice(index === null ? docks[dock].length : Math.min(index, docks[dock].length), 0, id);
    this.apply({ ...this.layout, docks });
    this.onArrange?.(docks);
  }

  /** Move a panel up or down within its dock. */
  shift(id, by) {
    const docks = this.arrangement();
    const dock = DOCKS.find((d) => docks[d].includes(id));
    if (!dock) return;
    const index = docks[dock].indexOf(id) + by;
    if (index < 0 || index >= docks[dock].length) return;
    this.move(id, dock, index);
  }

  /** While a panel is dragged, every dock is a place to drop it -- even an empty one. */
  dragging(id) {
    this._dragged = id;
    this.host.classList.toggle("is-dragging-panel", !!id);
    if (!id) this._clearMarker();
  }

  _clearMarker() {
    this._marker.remove();
    Object.values(this.elements).forEach((el) => el.classList.remove("is-drop-target"));
  }

  _indexAt(dock, event) {
    const across = dock === "bottom";
    const panels = [...this.elements[dock].children].filter((c) => c.dataset.panel && c.dataset.panel !== this._dragged);
    const at = across ? event.clientX : event.clientY;
    const index = panels.findIndex((p) => {
      const r = p.getBoundingClientRect();
      return at < (across ? r.left + r.width / 2 : r.top + Math.min(r.height / 2, 40));
    });
    return { index: index < 0 ? panels.length : index, panels };
  }

  _dropZone(dock) {
    const el = this.elements[dock];
    el.addEventListener("dragover", (event) => {
      if (!this._dragged || !event.dataTransfer.types.includes(MIME)) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
      const { index, panels } = this._indexAt(dock, event);
      Object.values(this.elements).forEach((x) => x.classList.toggle("is-drop-target", x === el));
      el.insertBefore(this._marker, panels[index] || null);
    });
    el.addEventListener("dragleave", (event) => {
      if (!el.contains(event.relatedTarget)) { el.classList.remove("is-drop-target"); this._marker.remove(); }
    });
    el.addEventListener("drop", (event) => {
      const id = event.dataTransfer.getData(MIME) || this._dragged;
      if (!id) return;
      event.preventDefault();
      const { index } = this._indexAt(dock, event);
      this.dragging(null);
      this.move(id, dock, index);
    });
  }
}

/**
 * Helper for a panel that fetches: `refresh()` runs `load()` when the panel is shown
 * and what it depends on changed (its `key()`), never while it is hidden.
 */
export function lazyPanel({ key, load }) {
  let visible = false;
  let loadedKey = null;
  const refresh = () => {
    if (!visible) return;
    const k = key();
    if (k === loadedKey) return;
    loadedKey = k;
    load();
  };
  return {
    refresh,
    invalidate() { loadedKey = null; refresh(); },
    show() { visible = true; refresh(); },
    hide() { visible = false; },
    get visible() { return visible; },
  };
}

/** A drag handle that resizes a dock by changing its width variable on `host`;
 * `onChange(px)` hears the size it was left at. */
export function splitter(host, variable, { side, min = 180, max = 640, onChange }) {
  const handle = h("div.splitter", { role: "separator", tabindex: 0,
    "aria-orientation": side === "bottom" ? "horizontal" : "vertical",
    "aria-label": t("Resize panel"), "data-tip": t("Drag to resize, or use the arrow keys. The size is kept with the layout.") });
  const read = () => parseFloat(getComputedStyle(host).getPropertyValue(variable)) || min;
  const set = (value) => {
    const px = Math.min(max, Math.max(min, value));
    host.style.setProperty(variable, `${px}px`);
    return px;
  };
  handle.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    const start = side === "bottom" ? event.clientY : event.clientX;
    const width = read();
    let last = width;
    const move = (e) => {
      const now = side === "bottom" ? e.clientY : e.clientX;
      last = set(width + (side === "left" ? now - start : start - now));
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      if (last !== width) onChange?.(last);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  });
  handle.addEventListener("keydown", (event) => {
    const grow = { left: "ArrowRight", right: "ArrowLeft", bottom: "ArrowUp" }[side];
    const shrink = { left: "ArrowLeft", right: "ArrowRight", bottom: "ArrowDown" }[side];
    if (event.key === grow) onChange?.(set(read() + 24));
    if (event.key === shrink) onChange?.(set(read() - 24));
  });
  return handle;
}
