// The menu bar and right-click menus, both built from contributions:
//   app.registerMenu({id, label, order})
//   app.registerMenuItem({menu, id, label, order, shortcut, run(app), checked?(app),
//                         enabled?(app), items?(app) -> [{label, run, checked}], separator?})
//   app.registerMenuItem({menu, id, command: "search.focus", label?, checked?}) -- a
//                         command's entry, with its run, its state and its key (keymap.js)
//   app.registerContextItem({target, id, label, order, when?(ctx, app), run(ctx, app),
//                            why?(ctx, app) -> the reason it is off now, or nothing})
// An element offers a right-click menu with data-context="post" (and data-* the
// items read); the ContextMenu key and Shift+F10 open it from the keyboard too.

import { h, clear } from "./dom.js";
import { eventKey, onMac, showKey } from "./keymap.js";
import { t } from "./i18n.js";

let openMenu = null;

function closeMenu() {
  if (!openMenu) return;
  const { box, anchor, cleanup } = openMenu;
  openMenu = null;
  cleanup();
  box.remove();
  anchor?.setAttribute("aria-expanded", "false");
  anchor?.classList.remove("is-open");
}

const EDGE = 4; // between a menu and the window's edge, and how far a submenu laps its menu

/** Where a submenu goes: beside its entry, on the right or else the left. Where the window
 * is too narrow for either, under its entry or else over it, as tall as fits there, so that
 * it neither leaves the window nor covers the entry under the pointer. It then covers the
 * menu's other entries.
 * @param {{left, right, top, bottom}} entry @param {{left, right}} menu
 * @param {{width, height}} size the submenu's own @param {{width, height}} room the window's
 * @returns {{left: number, top: number, height: number, covers: boolean}} `height` is the
 * most it may take */
export function submenuPlace(entry, menu, size, room) {
  const fit = (at, length, whole) => Math.max(EDGE, Math.min(at, whole - EDGE - length));
  const right = menu.right - EDGE;
  const left = menu.left + EDGE - size.width;
  if (right + size.width <= room.width || left >= 0) {
    return { left: right + size.width <= room.width ? right : left,
      top: fit(entry.top, size.height, room.height), height: room.height - 2 * EDGE, covers: false };
  }
  const below = room.height - EDGE - entry.bottom;
  const above = entry.top - EDGE;
  const under = size.height <= below || below >= above;
  return { left: fit(entry.left + 2 * EDGE, size.width, room.width),
    top: under ? entry.bottom : Math.max(EDGE, entry.top - size.height), height: under ? below : above,
    covers: true };
}

/** Show a list of entries as a menu at a point or under an anchor. */
function showMenu(entries, { x, y, anchor, focusFirst = false }) {
  closeMenu();
  const box = h("div.menu", { role: "menu" });
  const buttons = [];
  let shown = null; // the open submenu: its entry, and whether it covers the menu's others
  const closeSub = () => { shown?.sub.remove(); shown = null; };
  for (const entry of entries) {
    if (entry.separator) { box.append(h("div.menu-separator", { role: "separator" })); continue; }
    const disabled = entry.enabled === false;
    const button = h("button.menu-entry", {
      type: "button", role: entry.checked === undefined ? "menuitem" : "menuitemcheckbox",
      "aria-checked": entry.checked === undefined ? undefined : String(!!entry.checked),
      disabled, "data-tip": entry.help,
      onclick: () => {
        if (entry.items) return;
        closeMenu();
        try { entry.run?.(); } catch (err) { console.error(err); }
      },
    },
    h("span.menu-check", { "aria-hidden": "true" }, entry.checked ? "✓" : ""),
    h("span.menu-label", entry.label),
    h("span.menu-shortcut", showKey(entry.shortcut) || (entry.items ? "›" : "")));
    if (entry.items) {
      const openSub = () => {
        closeSub();
        const sub = h("div.menu.sub", { role: "menu" });
        for (const item of entry.items()) {
          if (item.separator) { sub.append(h("div.menu-separator")); continue; }
          sub.append(h("button.menu-entry", { type: "button", role: item.checked === undefined ? "menuitem" : "menuitemradio",
            "aria-checked": item.checked === undefined ? undefined : String(!!item.checked),
            disabled: item.enabled === false, "data-tip": item.help,
            onclick: () => { closeMenu(); item.run(); } },
          h("span.menu-check", item.checked ? "•" : ""), h("span.menu-label", item.label),
          h("span.menu-shortcut", showKey(item.shortcut))));
        }
        if (!sub.childElementCount) sub.append(h("div.menu-empty", t("Nothing here yet")));
        box.append(sub);
        const at = submenuPlace(button.getBoundingClientRect(), box.getBoundingClientRect(),
          sub.getBoundingClientRect(), { width: innerWidth, height: innerHeight });
        sub.style.setProperty("left", `${at.left}px`);
        sub.style.setProperty("top", `${at.top}px`);
        sub.style.setProperty("max-height", `${at.height}px`);
        shown = { button, sub, covers: at.covers };
      };
      // One that covers the menu opens on a click, and closes on the next: opened in passing,
      // it would hide the entries below from a pointer on its way to them.
      button.addEventListener("pointerenter", () => {
        if (shown?.button === button) return;
        openSub();
        if (shown.covers) closeSub();
      });
      // Opened by a key, the focus goes into it: left on the entry, the next arrow would go on
      // in the menu and close it.
      const goIn = () => { openSub(); shown.sub.querySelector("button:not(:disabled)")?.focus(); }; // i18n: code
      button.addEventListener("click", (event) => {
        if (event.detail === 0) goIn(); // Enter or Space: a click no pointer made
        else if (shown?.button === button && shown.covers) closeSub();
        else openSub();
      });
      button.addEventListener("keydown", (e) => { if (e.key === "ArrowRight") goIn(); });
    } else {
      button.addEventListener("pointerenter", closeSub);
    }
    buttons.push(button);
    box.append(button);
  }
  document.body.append(box);
  const b = box.getBoundingClientRect();
  if (anchor) {
    const r = anchor.getBoundingClientRect();
    x = r.left;
    y = r.bottom;
  }
  box.style.setProperty("left", `${Math.max(EDGE, Math.min(x, innerWidth - b.width - EDGE))}px`);
  box.style.setProperty("top", `${y + b.height > innerHeight ? Math.max(EDGE, y - b.height) : y}px`);
  const onDown = (event) => { if (!box.contains(event.target) && !anchor?.contains(event.target)) closeMenu(); };
  const onKey = (event) => {
    // Up and down go through the list the focus is in: the open submenu, or else the menu,
    // whose own submenu then closes, as it could cover the entry they go to.
    const inSub = !!shown?.sub.contains(document.activeElement);
    const items = [...(inSub ? shown.sub : box).querySelectorAll(":scope > .menu-entry:not(:disabled)")]; // i18n: code
    const index = items.indexOf(document.activeElement);
    const goTo = (i) => { event.preventDefault(); if (!inSub) closeSub(); items[i % items.length]?.focus(); };
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); const a = anchor; closeMenu(); a?.focus(); }
    else if (event.key === "ArrowDown") goTo(index + 1);
    else if (event.key === "ArrowUp") goTo(Math.max(index, 0) - 1 + items.length);
    else if (event.key === "ArrowLeft" && inSub) { event.preventDefault(); const { button } = shown; closeSub(); button.focus(); }
  };
  document.addEventListener("pointerdown", onDown, true);
  document.addEventListener("keydown", onKey, true);
  window.addEventListener("blur", closeMenu);
  openMenu = { box, anchor, cleanup: () => {
    document.removeEventListener("pointerdown", onDown, true);
    document.removeEventListener("keydown", onKey, true);
    window.removeEventListener("blur", closeMenu);
  } };
  if (focusFirst) buttons.find((x) => !x.disabled)?.focus();
  return box;
}

function entriesFor(app, menuId) {
  const commands = new Map(app.commands().map((c) => [c.id, c]));
  const { byCommand } = app.keymap();
  return app.sorted("menuItems").filter((item) => item.menu === menuId).map((item) => {
    if (item.separator) return { separator: true };
    const id = item.command || `menu:${item.id}`;
    const command = commands.get(id) || {};
    const label = item.label ?? command.label;
    const enabled = item.enabled || command.enabled;
    const run = item.command ? command.run : item.run;
    const on = (enabled ? enabled(app) : true) && (!item.command || !!run);
    // An entry that's off says why in its tooltip, as its key does when pressed.
    const why = !on && enabled ? (item.why || command.why)?.(app) : null;
    return {
      label: typeof label === "function" ? label(app) : label,
      shortcut: byCommand.get(id)?.[0] ?? (item.command ? "" : item.shortcut), help: why || (item.help ?? command.help),
      checked: item.checked ? item.checked(app) : undefined,
      enabled: on,
      items: item.items ? () => item.items(app) : undefined,
      run: () => run?.(app),
    };
  });
}

/** The menu bar: one button per registered menu. */
export function menuBar(app) {
  const bar = h("nav.menus", { role: "menubar", "aria-label": t("Menu") });
  const draw = () => {
    clear(bar);
    for (const menu of app.sorted("menus")) {
      const button = h("button.menu-title", { type: "button", role: "menuitem", "aria-haspopup": "menu",
        "aria-expanded": "false" }, menu.label);
      const open = (focusFirst) => {
        showMenu(entriesFor(app, menu.id), { anchor: button, focusFirst });
        button.setAttribute("aria-expanded", "true");
        button.classList.add("is-open");
      };
      button.addEventListener("click", () => (openMenu?.anchor === button ? closeMenu() : open(false)));
      button.addEventListener("pointerenter", () => { if (openMenu && openMenu.anchor !== button && bar.contains(openMenu.anchor)) open(false); });
      button.addEventListener("keydown", (event) => {
        if (event.key === "ArrowDown" || event.key === "Enter" || event.key === " ") { event.preventDefault(); open(true); }
        const titles = [...bar.children];
        const i = titles.indexOf(button);
        if (event.key === "ArrowRight") titles[(i + 1) % titles.length].focus();
        if (event.key === "ArrowLeft") titles[(i - 1 + titles.length) % titles.length].focus();
      });
      bar.append(button);
    }
  };
  app.on("contribution", ({ kind }) => { if (kind === "menus") draw(); });
  draw();
  return bar;
}

/** Why a command is off: its own words, or a plain line naming it. */
export function whyOff(app, command) {
  const label = typeof command.label === "function" ? command.label(app) : command.label;
  return command.why?.(app) || t("“{command}” isn't available right now.", { command: label || command.id });
}

/** A key pressed in an open dropdown is the dropdown's, and so is a press beside it: the Escape
 * or the click that closes its list must not close the dialog it is in too, with what was typed
 * there. Needed only where the list is the page's own (app.css); a list the browser shows keeps
 * its keys to itself. */
export function installDropdowns() {
  if (!globalThis.CSS?.supports?.("appearance", "base-select")) return; // i18n: code
  window.addEventListener("keydown", (event) => {
    if (event.target.closest?.("select")?.matches(":open")) event.stopPropagation(); // i18n: code
  }, true);
  window.addEventListener("pointerdown", (event) => {
    const open = document.querySelector("select:open"); // i18n: code
    if (open && !open.contains(event.target)) event.stopPropagation();
  }, true);
}

const isTyping = (el) => el?.closest?.("input, textarea, select, [contenteditable]"); // i18n: code

/** Keyboard shortcuts: each key runs the command that wins it (keymap.js). */
export function installShortcuts(app) {
  document.addEventListener("keydown", (event) => {
    if (event.defaultPrevented) return;
    const dialog = document.querySelector(".scrim"); // Its keys are its own.
    const key = eventKey(event);
    if (!key) return;
    const id = app.keymap().byKey.get(key)?.command;
    const command = id && app.command(id);
    if (!command?.run) return;
    // Plain keys and edit keys belong to a text field while one is focused. On a Mac,
    // Option's do too: it types characters ("|" is Option+7 on a German keyboard).
    const plain = !event.ctrlKey && !event.metaKey && (!event.altKey || onMac());
    if (isTyping(event.target) && (plain || /^Ctrl\+([ZYACVX]|Shift\+Z)$/.test(key))) return;
    if (dialog) {
      const over = command.overDialog?.(app);
      if (over) { event.preventDefault(); over(); }
      return;
    }
    const off = command.enabled && !command.enabled(app);
    // Escape backs out of whatever is open. With nothing to back out of, it does
    // nothing, as everywhere, and there is nothing to say about it.
    if (off && key === "Escape") return;
    event.preventDefault();
    if (off) {
      // Any other key that does nothing looks broken: say why, and what to do instead.
      app.toast(whyOff(app, command));
      return;
    }
    try { command.run(app); } catch (err) { console.error(err); }
  });
}

/** Right-click menus for every element that declares a data-context. */
/** The right-click entries for `target` that also ask to be shown on the thing itself
 * ({inline: true}), as buttons: what a row offers at a glance. `ctx` is what a
 * right-click there would be given. */
export function inlineItems(app, target, ctx, make) {
  const full = { target, ...ctx };
  return app.sorted("contextItems")
    .filter((item) => item.target === target && item.inline && !item.separator && (!item.when || item.when(full, app)))
    .map((item) => make({ label: typeof item.label === "function" ? item.label(full, app) : item.label,
      help: item.help, run: () => item.run(full, app) }));
}

export function installContextMenus(app) {
  const open = (el, x, y) => {
    const ctx = { target: el.dataset.context, el, ...el.dataset };
    const items = app.sorted("contextItems").filter((item) => item.target === ctx.target
      && (!item.when || item.when(ctx, app)));
    if (!items.length) return false;
    showMenu(items.map((item) => {
      if (item.separator) return { separator: true };
      const why = item.why?.(ctx, app);
      return { label: typeof item.label === "function" ? item.label(ctx, app) : item.label,
        shortcut: item.shortcut, enabled: !why, help: why || undefined, run: () => item.run(ctx, app) };
    }), { x, y, focusFirst: true });
    return true;
  };
  document.addEventListener("contextmenu", (event) => {
    const el = event.target.closest?.("[data-context]");
    if (el && open(el, event.clientX, event.clientY)) event.preventDefault();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "ContextMenu" && !(event.key === "F10" && event.shiftKey)) return;
    const el = document.activeElement?.closest?.("[data-context]");
    if (!el) return;
    const r = el.getBoundingClientRect();
    if (open(el, r.left + 8, r.bottom)) event.preventDefault();
  });
}

export { closeMenu };
