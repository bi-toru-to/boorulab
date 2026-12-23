// The app object and its contribution points: the client API extensions use.
//
// Everything the app shows is contributed: screens, panels, actions, result views,
// filter widgets, tooltip providers, settings, themes and layouts. The core registers
// its own pieces through the same calls an extension makes (see core.js), so this API
// is exercised by the app itself, not only documented.
//
// An extension's web folder has an index.js whose default export is
//   { name: "my-extension", api: 1, setup(app) { app.registerPanel({...}); } }
// A failure inside an extension -- in setup or in one of its panels -- is caught at
// that boundary and shown there; the rest of the app keeps working.
//
// An extension made to be extended in turn opens a point of its own -- a catalogue of
// games, say -- and others add to it with app.register(kind, spec), in any load order:
//   const games = app.openPoint("games", { label: "games", help: "…" });
//   app.register("games", { id: "snake", label: "Snake", start(box, job) { … } });
//   games.entries()  // everything added, by order then id
//
// Keyboard shortcuts are commands' (see keymap.js): app.registerCommand({id, shortcut,
// run}), app.registerKeybinding({key, command}); app.keysFor(id) says which keys a
// command has after yours, extensions' and the app's own are weighed.

import * as api from "./api.js";
import { t, tn } from "./i18n.js";
import { commandsOf, resolveKeymap } from "./keymap.js";
import { Store } from "./store.js";
import { h, fill, clear, num, short, bytes, format } from "./dom.js";
import { openDialog, confirmDialog } from "./dialog.js";
import { showNotice } from "./notices.js";
import { Undos } from "./undo.js";

/** The building blocks an extension's web part makes its pieces with, as the app's own
 * are made: elements (h, fill, clear), numbers, sizes and dates in the user's
 * language, and dialogs -- and, added by the app's own pieces before any extension
 * loads, its forms: schemaForm(schema, values, onChange), tagFiles(options, onChange) --
 * the Save dialog's tag-file options -- and folderField({label, value, placeholder}). Kept stable for extensions; the app's own modules
 * are not. */
const UI = {
  h, fill, clear, num, short, bytes, openDialog, confirmDialog,
  /** A date and time -- an ISO string or a Date -- as the user's language writes it. */
  date: (value) => (value ? format("datetime").format(value instanceof Date ? value
    : new Date(/[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`)) : ""),
};

/** The version of this client API. An extension asking for a newer one is refused. */
export const API_VERSION = 1;

const KINDS = ["screens", "panels", "actions", "views", "widgets", "tooltips", "settings",
  "themes", "layouts", "menus", "menuItems", "contextItems", "tileLabels", "commands",
  "keybindings", "suggesters"];

/** Results kept for answers already fetched, so going back costs nothing. */
const MEMO_SIZE = 60;

export class App extends EventTarget {
  constructor() {
    super();
    this.api = api;
    /** Translation, for extensions as for the core: see core/i18n.js. */
    this.t = t;
    this.tn = tn;
    /** Elements, formats and dialogs for an extension's pieces (see UI above). */
    this.ui = UI;
    this.store = new Store({ settings: {}, catalog: null, info: null, db: null });
    /** @type {Record<string, Map<string, object>>} */
    this.contrib = Object.fromEntries(KINDS.map((kind) => [kind, new Map()]));
    /** Extensions as loaded: {id, name, source, error, contributed} */
    this.extensions = [];
    /** Points extensions opened for each other: kind -> {id, label, help, owner} */
    this.points = new Map();
    /** What Ctrl+Z can undo besides the search: see `toast`. */
    this.undos = new Undos((err) => this.toast(err.message, "error"));
    this._owner = "core";
    this._memo = new Map();
    this._memoGeneration = 0;
  }

  // -- contribution points --------------------------------------------------------

  _add(kind, spec, key = spec.id) {
    if (!key) throw new Error(`a ${kind.slice(0, -1)} needs an id`); // i18n: code
    const entry = { ...spec, id: key, owner: this._owner };
    (this.contrib[kind] ||= new Map()).set(key, entry);
    const ext = this.extensions.find((e) => e.id === this._owner);
    if (ext) (ext.contributed[kind] ||= []).push(key);
    this.dispatchEvent(new CustomEvent("contribution", { detail: { kind, id: key } }));
    return entry;
  }

  /** A top-level screen: {id, label, help, order, render(container, app) -> {show?, hide?}} */
  registerScreen(spec) { return this._add("screens", spec); }
  /** A dockable panel: {id, title, help, render(container, app) -> {destroy?}} */
  registerPanel(spec) { return this._add("panels", spec); }
  /** An action on the selection: {id, label, help, order, primary?, run(app), shown?(app),
   * enabled?(app), why?(app), command?}. `why` says why it is off and what to do, as the
   * greyed-out button's tooltip and when its key is pressed. */
  registerAction(spec) { return this._add("actions", spec); }
  /** A results view: {id, label, help, order, render(container, app) -> {destroy?}} */
  registerView(spec) { return this._add("views", spec); }
  /** A control for a filter's widget hint: create(field, value, onChange, app) -> Element */
  registerWidget(type, create) { return this._add("widgets", { create }, type); }
  /** A tooltip source: provide(key) -> string | null, asked in registration order. */
  registerTooltips(id, provide) { return this._add("tooltips", { provide }, id); }
  /** A setting: {id, label, help, default, type: "range" (min, max, step, unit) | "bool" |
   * "select" (choices) | "number" | "text" | "custom" (render(app) -> Element), section?,
   * sectionLabel? -- a section of its own, beside the built-in ones -- restart?}. */
  registerSetting(spec) {
    // Settings share one file: a name another owner holds is refused, so no extension
    // takes over the app's setting or another's (nor takes it away if its setup fails).
    const held = this.contrib.settings?.get(spec.id);
    if (held && held.owner !== this._owner) {
      const whose = held.owner === "core" ? "one of the app's own" : `${held.owner}'s`; // i18n: code
      throw new Error(`the setting "${spec.id}" is ${whose}: name yours after your extension, ` + // i18n: code
        `e.g. "${this._owner}_${spec.id}"`); // i18n: code
    }
    return this._add("settings", spec);
  }
  /** Settings extensions declared in Python (``info.settings``), each registered as its
   * extension's own; one refused is that extension's error, and the rest go on. */
  registerServerSettings(list) {
    for (const spec of list || []) {
      const owner = spec.owner || "core";
      const previous = this._owner;
      this._owner = owner;
      try {
        this.registerSetting(spec);
      } catch (err) {
        const ext = this.extensions.find((e) => e.id === owner);
        if (ext) ext.error = String(err?.message || err);
        console.error(`extension ${owner}:`, err); // i18n: code
      } finally {
        this._owner = previous;
      }
    }
  }
  /** A theme: {id, label, href, order?} -- a CSS file of token overrides. The plain
   *  built-in themes come first (1-3), the others at 40, the user's at 60. */
  registerTheme(spec) { return this._add("themes", spec); }
  /** What a thumbnail can say of its post: {id, label, help, order, text(post), icon?(post),
   * level?(post), iconReplaces?} (see workbench/tile_labels.js). */
  registerTileLabel(spec) { return this._add("tileLabels", spec); }
  /** A layout: {id, label, help, shortcut, docks: {left: [], right: [], bottom: []}} */
  registerLayout(spec) { return this._add("layouts", spec); }
  /** A menu in the menu bar: {id, label, order} */
  registerMenu(spec) { return this._add("menus", spec); }
  /** A menu entry: {menu, id, label, order, shortcut, help, run(app), checked?(app),
   * enabled?(app), items?(app) for a submenu, separator?} */
  registerMenuItem(spec) { return this._add("menuItems", spec); }
  /** A right-click entry: {target, id, label, order, when?(ctx, app), run(ctx, app)};
   * inline: true also shows it as a button where the screen offers them (a History
   * folder's row: target "ledger-run"). For target "post", ctx.id is the post's id on its
   * own site and ctx.key what the store's `selected` and `picked` hold for it: the id
   * too, or "site:id" in a search over several sites, where two posts can share an id. */
  registerContextItem(spec) { return this._add("contextItems", spec); }
  /** Something the keyboard can do: {id, label, help, shortcut, run(app), enabled?(app),
   * why?(app)}: `why` is said when its key is pressed while it is off, and on its menu item.
   * Keys are bound to its id, so keep the id; a menu item shows it with {command: id}. */
  registerCommand(spec) { return this._add("commands", spec); }
  /** Another key for a command: {key, command}; command null takes the key from
   * whichever command has it. An extension's key wins over the app's own. */
  registerKeybinding(spec) {
    return this._add("keybindings", spec, spec.id || `${spec.key} ${spec.command ?? "-"}`);
  }
  /** A source of the search box's suggestions: {id, label, help, order, suggest(word,
   * ctx, app) -> [{name, category?, note?, help?, partial?}] or a promise of them}. It
   * is asked beside the server's sources (catalog.suggesters), and placed by order. */
  registerSuggester(spec) { return this._add("suggesters", spec); }

  // -- keyboard -----------------------------------------------------------------------

  /** Every command: registered ones, and menu items and layouts with a shortcut. */
  commands() { return commandsOf(this); }
  command(id) { return this.commands().find((c) => c.id === id) || null; }
  /** Who has which key now: {byKey, byCommand} (keymap.js). */
  keymap() {
    return resolveKeymap(this.commands(), [...(this.contrib.keybindings?.values() || [])],
      this.settings?.keys || {});
  }
  /** The keys a command has, first the one to show. */
  keysFor(id) { return this.keymap().byCommand.get(id) || []; }

  /**
   * Open a point other extensions add to: {label, help}. Opening one already opened --
   * or added to by an extension that loaded first -- returns it; the first to give a
   * label owns it. Returns {kind, entries(), get(id)}.
   */
  openPoint(kind, { label, help } = {}) {
    if (!/^[a-z][\w-]{0,63}$/i.test(String(kind))) throw new Error(`not a point's name: ${kind}`); // i18n: code
    if (KINDS.includes(kind)) throw new Error(`${kind} is one of the app's own; register to it`); // i18n: code
    const point = this.points.get(kind) || { id: kind, label: "", help: "", owner: null };
    if (label && !point.label) {
      Object.assign(point, { label, help: help || "", owner: this._owner });
      const ext = this.extensions.find((e) => e.id === this._owner);
      if (ext) (ext.contributed.points ||= []).push(kind);
    }
    this.points.set(kind, point);
    this.contrib[kind] ||= new Map();
    return { kind, entries: () => this.sorted(kind), get: (id) => this.contrib[kind]?.get(id) };
  }

  /** Add to any point by its kind: one an extension opened, or one of the app's own. */
  register(kind, spec, key = spec.id) {
    if (!KINDS.includes(kind)) this.openPoint(kind);
    return this._add(kind, spec, key);
  }

  /** Withdraw a contribution (a layout you deleted, say). */
  remove(kind, id) {
    if (!this.contrib[kind]?.delete(id)) return false;
    this.dispatchEvent(new CustomEvent("contribution", { detail: { kind, id, removed: true } }));
    return true;
  }

  sorted(kind) {
    return [...(this.contrib[kind]?.values() || [])].sort(
      (a, b) => (a.order ?? 50) - (b.order ?? 50) || a.id.localeCompare(b.id));
  }

  /** The themes as the lists show them: by order, then by the name shown (a theme of
   *  one's own may be named in its file, and a built-in one's name is translated). */
  themeList() {
    const name = (theme) => String(theme.label ?? theme.id);
    return this.sorted("themes").sort(
      (a, b) => (a.order ?? 50) - (b.order ?? 50) || name(a).localeCompare(name(b)));
  }

  // -- extensions -------------------------------------------------------------------

  /** Run an extension's setup inside its own boundary. */
  use(extension, { id, source }) {
    const record = { id, name: extension?.name || id, source, error: null, contributed: {} };
    this.extensions.push(record);
    const previous = this._owner;
    this._owner = id;
    try {
      if (!extension || typeof extension.setup !== "function") {
        throw new Error("its index.js must export default { setup(app) { … } }"); // i18n: code
      }
      if ((extension.api ?? 1) > API_VERSION) {
        throw new Error(`needs client API ${extension.api}; this app offers ${API_VERSION}`); // i18n: code
      }
      extension.setup(this);
    } catch (err) {
      record.error = String(err?.message || err);
      for (const [kind, keys] of Object.entries(record.contributed)) {
        if (kind !== "points") keys.forEach((key) => this.contrib[kind]?.delete(key));
      }
      this._closePoints(id);
      console.error(`extension ${id}:`, err); // i18n: code
    } finally {
      this._owner = previous;
    }
    return record;
  }

  /** After a failed setup: the points it opened go if empty, else lose their owner. */
  _closePoints(id) {
    for (const [kind, point] of this.points) {
      if (point.owner !== id) continue;
      if (!this.contrib[kind]?.size) { this.points.delete(kind); delete this.contrib[kind]; }
      else Object.assign(point, { label: "", help: "", owner: null });
    }
  }

  /** Import the web folder of every extension the server loaded. */
  async loadExtensions(list) {
    for (const ext of list.filter((e) => e.web)) {
      try {
        const module = await import(`/ext/${encodeURIComponent(ext.id)}/index.js`); // i18n: code
        this.use(module.default, { id: ext.id, source: ext.source });
      } catch (err) {
        this.extensions.push({ id: ext.id, name: ext.name, source: ext.source,
          error: `could not load its index.js: ${err?.message || err}`, contributed: {} }); // i18n: code
      }
    }
  }

  /**
   * Render something inside an error boundary: if it throws, the container shows
   * what failed and the rest of the page is untouched.
   */
  guard(container, label, render) {
    try {
      return render() || {};
    } catch (err) {
      console.error(label, err);
      fill(container, h("div.boundary", { role: "alert" },
        h("strong", t("{part} stopped working.", { part: label })), " ",
        String(err?.message || err)));
      return {};
    }
  }

  // -- shared services ---------------------------------------------------------------

  /** Tooltip text for a key such as "filter:min_score", from the first provider that knows. */
  tip(key) {
    for (const provider of this.sorted("tooltips")) {
      try {
        const text = provider.provide(key, this);
        if (text) return text;
      } catch (err) { console.error(err); }
    }
    return null;
  }

  /**
   * An operation's answer, fetched once per distinct request and kept (a few dozen):
   * for answers that only change when the query does -- the funnel, tag lists,
   * statistics, a post -- so switching layouts, views or posts back and forth is free.
   */
  async memo(name, payload, options = {}) {
    const key = `${name} ${JSON.stringify(payload)}`;
    if (this._memo.has(key)) {
      const value = this._memo.get(key);
      this._memo.delete(key);
      this._memo.set(key, value);
      return value;
    }
    const generation = this._memoGeneration;
    const value = await api.op(name, payload, options);
    // Asked before a forget(): the answer may be what was forgotten, so it is not kept.
    if (generation !== this._memoGeneration) return value;
    this._memo.set(key, value);
    while (this._memo.size > MEMO_SIZE) this._memo.delete(this._memo.keys().next().value);
    return value;
  }

  /** Drop every kept answer, and any still on its way. */
  forget() {
    this._memo.clear();
    this._memoGeneration = (this._memoGeneration || 0) + 1;
  }

  get settings() { return this.store.get("settings"); }
  get catalog() { return this.store.get("catalog"); }

  /** Change settings: applied here at once, then saved one request at a time, in
   * order, so quick changes (layouts switched rapidly) end where the user stopped. */
  saveSettings(patch) {
    this.store.set({ settings: { ...this.settings, ...patch } });
    this._saving = (this._saving || Promise.resolve())
      .catch(() => {})
      .then(() => api.op("settings_update", { patch }))
      .then(({ settings }) => settings, (err) => {
        this.toast(t("The setting was not saved: {error}", { error: err.message }), "error");
        throw err;
      });
    return this._saving;
  }

  /** A short message in a corner, clear of an open dialog's controls; `kind` is "info",
   * "ok" or "error". `action`, {label, run}, adds a button -- "Undo", "Open the folder".
   * It goes by itself after a time to read it, or with its ×. Returns `{close}`, for a
   * message that stops being true before that.
   *
   * An action that undoes something says `undoes: true`, and Ctrl+Z does it too while the
   * notice is there; after that only where its `lasting()` says so. Its `run` then gives
   * null when it was refused for now, and false when it is too late, for this and for the
   * earlier ones with the same `about`. */
  toast(message, kind = "info", action = null) {
    if (!action?.undoes) return showNotice(message, kind, action);
    const offer = this.undos.add(action);
    const notice = showNotice(message, kind,
      { label: action.label, run: () => this.undos.use(offer), gone: () => this.undos.gone(offer) });
    offer.close = notice.close;
    return notice;
  }

  emit(type, detail) { this.dispatchEvent(new CustomEvent(type, { detail })); }
  on(type, fn) {
    const listener = (event) => fn(event.detail);
    this.addEventListener(type, listener);
    return () => this.removeEventListener(type, listener);
  }
}
