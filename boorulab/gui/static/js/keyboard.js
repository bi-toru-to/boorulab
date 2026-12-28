// The keyboard: Help > Keyboard shortcuts, and Settings > Keyboard, where any command --
// the app's or an extension's -- gets the keys you choose. Both read the keymap
// (core/keymap.js), so they say whose each key is, and which key an extension or your
// own choice took from another command.

import { h } from "./core/dom.js";
import { openDialog, closeAllDialogs } from "./core/dialog.js";
import { eventKey, normalize, showKey, slotOf } from "./core/keymap.js";
import { words } from "./core/form.js";
import { openSettings } from "./dialogs.js";
import { t } from "./core/i18n.js";

/** Keys the app reads where they are pressed, not through commands. */
const fixed = () => [["Enter", t("Search now (typing searches after a pause)")],
  ["Escape", t("Close a dialog or menu")], ["Shift+F10", t("The right-click menu of what has focus")],
  [t("Arrow keys, Home, End"), t("In the results: move between the posts")],
  ["Enter", t("In the results: enlarge the post that has focus")],
  [t("Space"), t("In the results: pick the post that has focus")],
  [t("Right, Left"), t("On a tag: its + (require) and − (exclude) buttons")]];

const labelOf = (app, c) => (typeof c.label === "function" ? c.label(app) : c.label) || c.id;
function ownerName(app, owner) {
  if (owner === "core") return "BooruLab";
  if (owner === "you") return t("you");
  return app.extensions.find((e) => e.id === owner)?.name || owner;
}

const groupNames = () => ({ app: t("The app"), file: t("File"), edit: t("Edit"), view: t("View"),
  search: t("Search"), help: t("Help"), layout: t("Layouts"), screen: t("Screens"), results: t("Results"),
  panel: t("Panels"), action: t("Actions on the search"), post: t("The selected post"),
  lightbox: t("An enlarged post"), menus: t("Extensions' menu entries") });

/** The commands by the part of their id before the dot (File, Edit, …), in order. */
function grouped(app) {
  const out = new Map();
  for (const c of app.commands()) {
    const group = c.id.startsWith("menu:") ? "menus" : c.id.split(".")[0];
    (out.get(group) || out.set(group, []).get(group)).push(c);
  }
  return out;
}

/** Each command's own keys that another command now has: id -> [{key, by, owner}]. */
function taken(app, map) {
  const out = new Map();
  for (const entry of map.byKey.values()) {
    for (const lost of entry.shadowed) {
      (out.get(lost.command) || out.set(lost.command, []).get(lost.command))
        .push({ key: entry.key, by: entry.command, owner: entry.owner });
    }
  }
  return out;
}

export function openShortcuts(app) {
  const map = app.keymap();
  const lost = taken(app, map);
  const rows = [];
  for (const c of app.commands()) {
    const mine = map.byCommand.get(c.id) || [];
    for (const key of mine) {
      const entry = map.byKey.get(slotOf(c.scope, key));
      const from = entry.owner === "core" ? null : t("from {owner}", { owner: ownerName(app, entry.owner) });
      const hides = entry.shadowed.map((s) => labelOf(app, app.command(s.command) || { id: s.command }));
      const where = c.scope === "lightbox" ? t("in an enlarged post") : c.scope ? t("in {scope}", { scope: c.scope }) : null;
      const notes = [where, from, hides.length ? t("instead of {commands}", { commands: hides.join(", ") }) : null];
      rows.push(h("tr", h("td", h("kbd", showKey(key))), h("td", labelOf(app, c),
        notes.some(Boolean) ? h("span.muted", ` — ${notes.filter(Boolean).join(", ")}`) : null)));
    }
    if (!mine.length && lost.has(c.id)) {
      rows.push(h("tr", h("td", h("span.muted", t("none"))), h("td", labelOf(app, c),
        h("span.muted", ` — ${lost.get(c.id).map((l) => t("{key} is {command}'s", { key: showKey(l.key),
          command: labelOf(app, app.command(l.by) || { id: l.by }) })).join(", ")}`))));
    }
  }
  openDialog({ title: t("Keyboard shortcuts"), size: "s", body: h("div.stack",
    h("table.table", h("tbody", fixed().map(([key, what]) => h("tr", h("td", h("kbd", showKey(key))), h("td", what))), rows)),
    h("div.button-row.start", h("button.button", { type: "button", onclick: () => {
      closeAllDialogs();
      openSettings(app, "keyboard");
    } }, t("Change shortcuts…")))) });
}

/** A key as its button shows it: where there is little room it goes on after a "+". */
const breakable = (key) => key.split(/(?<=\+)/).flatMap((part, i) => (i ? [h("wbr"), part] : [part]));

/** Make a change that may move what `find` gives, and scroll `pane` by as much, so that it
 * stays where it was. */
export function inPlace(pane, find, change) {
  const top = () => find()?.getBoundingClientRect().top;
  const was = top();
  change();
  const now = top();
  if (pane && was !== undefined && now !== undefined) pane.scrollTop += now - was;
}

/** Settings > Keyboard: every command with two keys to set -- its key and an
 * alternate that does the same -- each to clear, and Reset for the ones it came with. */
export function keyboardSection(app) {
  const box = h("div.stack");
  let capture = null;
  const stopCapture = () => {
    if (!capture) return;
    window.removeEventListener("keydown", capture, true);
    capture = null;
  };
  // A long key makes its column wider, and the rows above take more lines or fewer: the
  // command whose key it is stays under the pointer.
  const still = (id, change) => inPlace(box.closest(".dialog-body"), // i18n: code
    () => [...box.querySelectorAll("tr")].find((row) => row.dataset.command === id), change);
  const save = async (id, list) => {
    const next = { ...(app.settings.keys || {}) };
    if (list === undefined) delete next[id]; else next[id] = list;
    try { await app.saveSettings({ keys: next }); } catch { /* the toast says so */ }
    still(id, draw);
  };
  let asked = null; // the button that says "Press keys…", and what it says otherwise
  /** Put the keys pressed next in slot `slot` (0 the key, 1 the alternate). */
  const listen = (c, button, has, slot) => {
    stopCapture();
    still(c.id, () => {
      asked?.button.replaceChildren(...asked.label);
      asked = { button, label: [...button.childNodes] };
      button.textContent = t("Press keys…");
    });
    capture = (event) => {
      if (!box.isConnected) { stopCapture(); return; }
      const key = eventKey(event);
      if (!key) return;
      event.preventDefault();
      event.stopPropagation();
      stopCapture();
      if (key === "Escape") { still(c.id, draw); return; }
      const before = app.keymap().byKey.get(slotOf(c.scope, normalize(key)));
      if (before?.command && before.command !== c.id) {
        const other = app.command(before.command);
        app.toast(t("{key} now runs “{command}” instead of “{other}”.", { key: showKey(key), command: labelOf(app, c),
          other: other ? labelOf(app, other) : before.command }));
      }
      const next = [...has];
      next[Math.min(slot, next.length)] = key;
      save(c.id, [...new Set(next)]);
    };
    window.addEventListener("keydown", capture, true);
  };
  const keySlot = (c, has, slot) => {
    const key = has[slot];
    const about = { command: labelOf(app, c), key: key ? showKey(key) : t("none") };
    const set = h("button.button.small.key-set", { type: "button", "aria-label": slot
      ? t("Alternate key for {command}: {key}. Press to change.", about)
      : t("Key for {command}: {key}. Press to change.", about),
    "data-tip": key ? t("Press to give it other keys.") : t("Press, then the keys it is to have.") }, key ? breakable(showKey(key)) : t("Set…"));
    set.addEventListener("click", () => listen(c, set, has, slot));
    const more = slot === 1 && has.length > 2 ? h("span.muted", ` +${has.length - 2}`) : null;
    return h("td.key-slot", h("div.key-keys", set, key ? h("button.mini", { type: "button", "aria-label": t("Remove {key}", { key: showKey(key) }),
      "data-tip": t("Remove {key}", { key: showKey(key) }), onclick: () => save(c.id, has.filter((k) => k !== key)) }, "×") : null, more));
  };
  const draw = () => {
    stopCapture();
    const map = app.keymap();
    const lost = taken(app, map);
    const user = app.settings.keys || {};
    const rows = [h("tr", h("th", t("Command")), h("th", t("Key")), h("th", t("Alternate")), h("th"))];
    const names = groupNames();
    for (const [group, commands] of grouped(app)) {
      rows.push(h("tr.keys-group", h("th", { colspan: 4 }, names[group] || words(group))));
      for (const c of commands) {
        const has = map.byCommand.get(c.id) || [];
        const note = lost.get(c.id)?.map((l) => t("{key} is now {command}'s", { key: showKey(l.key),
          command: labelOf(app, app.command(l.by) || { id: l.by }) })
          + (l.owner === "core" ? "" : ` (${ownerName(app, l.owner)})`)).join("; ");
        rows.push(h("tr", { dataset: { command: c.id } }, h("td", { "data-tip": c.help || undefined }, labelOf(app, c),
          c.owner && c.owner !== "core" ? h("span.muted", ` — ${ownerName(app, c.owner)}`) : null,
          note ? h("p.field-help.warn", note) : null),
        keySlot(c, has, 0), keySlot(c, has, 1),
        h("td.key-actions", c.id in user ? h("button.button.small", { type: "button",
          "data-tip": t("Back to the keys it came with."), onclick: () => save(c.id, undefined) }, t("Reset")) : null)));
      }
    }
    // Both at once: taken out one by one, the text goes before the button that has focus,
    // and the list moves by the text's height.
    box.replaceChildren(h("p.field-help", t("Press a key's button, then the keys you want (Escape cancels). The alternate " +
      "key does the same as the first. Your keys win over any other command's, and an extension's keys win " +
      "over the app's own. Help → Keyboard shortcuts lists which command has which key.")), h("table.table.keys-table", h("tbody", rows)));
  };
  draw();
  return box;
}
