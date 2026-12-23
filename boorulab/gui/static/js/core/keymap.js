
import { t } from "./i18n.js";// Keyboard shortcuts: commands, the keys bound to them, and who wins a key.
//
// A command is anything the keyboard can do, under an id that stays put ("search.focus",
// "edit.undo"): app.registerCommand({id, label, help, shortcut, run(app), enabled?(app),
// scope?}). Its `shortcut` is its own key, or a list of them; app.registerKeybinding({key,
// command}) binds another, and {key, command: null} takes a key from whoever has it. A
// command runs under no dialog, unless its overDialog(app) gives what it does there. A
// command with a `scope` ("lightbox") is run only where that scope reads keys -- an
// enlarged post -- so its keys do not meet the app's others. A menu item that names a
// command ({menu, id, command}) shows its key; one with a shortcut and a run of its own
// is a command too (id "menu:<its id>"). So is every layout ("layout.<id>"), screen
// ("screen.<id>"), results view ("results.<id>"), panel ("panel.<id>", shown or hidden)
// and action ("action.<id>", unless it names a command), extensions' included. An action
// that names a command is that command's button, and the command is enabled only when the
// button is.
//
// Who wins a key: yours (Settings > Keyboard: settings.keys, by command id) over an
// extension's, an extension's over the app's; of two of the same rank, the one added
// later. Your keys for a command replace its others. What loses is kept, so the
// shortcuts list and Settings can say which keys are taken from whom.

const NAMED = Object.fromEntries(["Escape", "Enter", "Tab", "Space", "Backspace", "Delete",
  "Insert", "Home", "End", "PageUp", "PageDown", "ArrowUp", "ArrowDown", "ArrowLeft",
  "ArrowRight", "ContextMenu"].map((k) => [k.toLowerCase(), k]));
const ORDER = ["Ctrl", "Alt", "Shift"];
const MODIFIER_KEYS = new Set(["Control", "Shift", "Alt", "Meta", "AltGraph", "OS"]);

function keyName(key) {
  if (key === " " || key.toLowerCase() === "space") return "Space";
  if (key.length === 1) return key.toUpperCase();
  const lower = key.toLowerCase();
  if (NAMED[lower]) return NAMED[lower];
  if (/^f\d{1,2}$/.test(lower)) return lower.toUpperCase();
  const alias = { esc: "Escape", up: "ArrowUp", down: "ArrowDown", left: "ArrowLeft", right: "ArrowRight",
    del: "Delete", ins: "Insert", pgup: "PageUp", pgdn: "PageDown", return: "Enter" }[lower];
  if (alias) return alias;
  return key[0].toUpperCase() + key.slice(1);
}

/** "ctrl+shift+f" -> "Ctrl+Shift+F": one spelling per key, so keys compare as text.
 * "" for nothing at all. Cmd and Meta count as Ctrl, as the app reads them. */
export function normalize(text) {
  const raw = String(text ?? "").trim();
  if (!raw) return "";
  const parts = raw === "+" ? ["+"] : raw.endsWith("++") ? [...raw.slice(0, -2).split("+"), "+"] : raw.split("+");
  const key = parts.pop();
  if (!key) return "";
  const mods = new Set(parts.map((p) => {
    const m = p.trim().toLowerCase();
    return m === "control" || m === "cmd" || m === "meta" || m === "command" ? "Ctrl"
      : m === "option" ? "Alt" : m.charAt(0).toUpperCase() + m.slice(1);
  }));
  return [...ORDER.filter((m) => mods.has(m)), keyName(key.trim() || key)].join("+");
}

/** A key press as normalize() spells it; "" for a modifier pressed alone. Shift is
 * left out of a character it already changed ("?" is Shift+/ on most keyboards). */
export function eventKey(event) {
  if (!event.key || MODIFIER_KEYS.has(event.key)) return "";
  const char = event.key.length === 1 && event.key !== " ";
  const mods = [];
  if (event.ctrlKey || event.metaKey) mods.push("Ctrl");
  if (event.altKey) mods.push("Alt");
  if (event.shiftKey && !(char && event.key.toLowerCase() === event.key.toUpperCase())) mods.push("Shift");
  return [...mods, keyName(event.key)].join("+");
}

const rankOf = (owner) => (owner === "core" ? 0 : 1);
const asList = (shortcut) => (Array.isArray(shortcut) ? shortcut : shortcut ? [shortcut] : []);

/** Where a key is looked up: "Ctrl+K", or "lightbox:ArrowLeft" for a scoped command's. */
export const slotOf = (scope, key) => (scope ? `${scope}:${key}` : key);

/**
 * Who has each key. `commands` are [{id, owner, shortcut, scope?}], `bindings` [{key,
 * command, owner}] (command null: the key does nothing), `user` {commandId: [keys]}.
 * Returns {byKey: Map(slot -> {key, command, owner, mine, shadowed: [{command, owner}]}),
 *  byCommand: Map(commandId -> [keys it has])}; a slot is the key, behind its scope's
 *  name for a scoped command (slotOf).
 */
export function resolveKeymap(commands, bindings = [], user = {}) {
  const scopes = new Map(commands.map((c) => [c.id, c.scope || ""]));
  const claims = [];
  const claim = (key, command, owner, rank, scope) => {
    const k = normalize(key);
    if (k) claims.push({ key: k, slot: slotOf(scope, k), command, owner, rank, seq: claims.length });
  };
  const mine = (id) => Object.prototype.hasOwnProperty.call(user, id);
  for (const c of commands) {
    if (!mine(c.id)) for (const key of asList(c.shortcut)) claim(key, c.id, c.owner, rankOf(c.owner), c.scope);
  }
  for (const b of bindings) {
    if (b.command == null || !mine(b.command)) {
      claim(b.key, b.command ?? null, b.owner, rankOf(b.owner), b.scope ?? scopes.get(b.command));
    }
  }
  for (const [id, keys] of Object.entries(user)) for (const key of keys || []) claim(key, id, "you", 2, scopes.get(id));

  const byKey = new Map();
  const byCommand = new Map();
  const groups = new Map();
  for (const c of claims) (groups.get(c.slot) || groups.set(c.slot, []).get(c.slot)).push(c);
  const winners = [];
  for (const [slot, group] of groups) {
    group.sort((a, b) => b.rank - a.rank || b.seq - a.seq);
    const [win, ...rest] = group;
    const shadowed = rest.filter((c) => c.command && c.command !== win.command)
      .map(({ command, owner }) => ({ command, owner }));
    byKey.set(slot, { key: win.key, command: win.command, owner: win.owner, mine: win.rank === 2, shadowed });
    if (win.command) winners.push(win);
  }
  // A command's keys in the order they were given: its first is the one shown.
  for (const win of winners.sort((a, b) => a.seq - b.seq)) {
    (byCommand.get(win.command) || byCommand.set(win.command, []).get(win.command)).push(win.key);
  }
  return { byKey, byCommand };
}

/** Every command an app has: those registered, menu items that carry a shortcut and a
 * run of their own, then one for each layout, screen, results view, panel and action. */
export function commandsOf(app) {
  const out = [...(app.contrib.commands?.values() || [])];
  for (const item of app.contrib.menuItems?.values() || []) {
    if (item.command || !item.shortcut || !item.run || item.items) continue;
    out.push({ id: `menu:${item.id}`, label: item.label, help: item.help, shortcut: item.shortcut,
      owner: item.owner, run: item.run, enabled: item.enabled });
  }
  const each = (kind) => (app.sorted ? app.sorted(kind) : [...(app.contrib[kind]?.values() || [])]);
  for (const l of each("layouts")) {
    out.push({ id: `layout.${l.id}`, label: t("{layout} layout", { layout: l.label }), help: l.help, shortcut: l.shortcut,
      owner: l.owner, run: (a) => a.emit("set-layout", l.id) });
  }
  for (const s of each("screens")) {
    out.push({ id: `screen.${s.id}`, label: t("Go to {screen}", { screen: s.label }), help: s.help, owner: s.owner,
      run: (a) => a.emit("show-screen", s.id) });
  }
  for (const v of each("views")) {
    out.push({ id: `results.${v.id}`, label: t("Results as {view}", { view: v.label }), help: v.help, owner: v.owner,
      run: (a) => a.emit("use-view", v.id) });
  }
  for (const p of each("panels")) {
    out.push({ id: `panel.${p.id}`, label: t("Show or hide the {panel} panel", { panel: p.title }), help: p.help, owner: p.owner,
      run: (a) => a.emit("panel-toggle", p.id) });
  }
  // As its button: shown, and enabled once a search selects something.
  const usable = (act) => (a) => (!act.shown || act.shown(a))
    && (act.enabled ? act.enabled(a) : !!a.store.get("count") && !a.store.get("idle"));
  for (const act of each("actions")) {
    if (act.command) {
      // The action is that command's button: its key and menu item work only when the
      // button would, so Ctrl+S can't save what a greyed-out Save… wouldn't.
      const i = out.findIndex((c) => c.id === act.command);
      if (i >= 0) {
        const command = out[i];
        const own = (a) => !command.enabled || command.enabled(a);
        out[i] = { ...command, enabled: (a) => own(a) && usable(act)(a),
          // Why it's off: the command's own reason first, then the button's.
          why: (a) => (!own(a) ? command.why?.(a) : !usable(act)(a) ? act.why?.(a) : null) || null };
      }
      continue;
    }
    out.push({ id: `action.${act.id}`, label: act.label, help: act.help, owner: act.owner,
      enabled: usable(act), why: act.why,
      run: (a) => act.run(a, document.querySelector(`.actions [data-action="${act.id}"]`) // i18n: code
        || document.querySelector(".actions") || document.body) });
  }
  return out;
}
