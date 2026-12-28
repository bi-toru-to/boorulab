// The app's own menus, tooltips and shortcuts as a Mac's: each key is written with a Mac's signs
// wherever it is shown, and redo has the key every Mac app has beside its other one.
import { test } from "node:test";
import assert from "node:assert/strict";

const heard = {}; // what the page listens for: type -> [listener]
let due = null; // what the tooltip's delay ends with

class FakeElement {
  constructor(tag) {
    Object.assign(this, { tag, dataset: {}, attrs: {}, classes: new Set(), childNodes: [], listeners: {}, isConnected: true,
      hidden: false, style: { setProperty() {} } });
    const { classes } = this;
    this.classList = { add: (name) => classes.add(name), remove: (name) => classes.delete(name),
      toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)) };
  }
  setAttribute(name, value) {
    this.attrs[name] = value;
    if (name.startsWith("data-")) this.dataset[name.slice(5).replace(/-(.)/g, (_, c) => c.toUpperCase())] = value;
  }
  removeAttribute(name) { delete this.attrs[name]; }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  append(...children) { this.childNodes.push(...children); }
  remove() {}
  focus() {}
  contains() { return false; }
  matches() { return false; }
  closest(selector) { return selector.startsWith("[data-tip]") && this.dataset.tip ? this : null; }
  querySelector() { return null; }
  getBoundingClientRect() { return { left: 0, top: 0, right: 100, bottom: 20, width: 100, height: 20 }; }
  get textContent() { return this.childNodes.map((c) => c.textContent ?? c).join(""); }
  set textContent(text) { this.childNodes = [text]; }
  is(name) { return this.classes.has(name); }
  all() { return this.childNodes.flatMap((c) => (c instanceof FakeElement ? [c, ...c.all()] : [])); }
  hear(name, event = {}) { for (const fn of this.listeners[name] || []) fn({ target: this, ...event }); }
}
const tooltip = new FakeElement("div");
Object.assign(globalThis, {
  Node: FakeElement, Element: FakeElement, innerWidth: 1280, innerHeight: 800,
  setTimeout: (fn) => { due = fn; return 1; }, clearTimeout: () => { due = null; },
  window: { addEventListener() {}, removeEventListener() {}, matchMedia: () => ({ matches: false }) },
  document: { documentElement: Object.assign(new FakeElement("html"), { lang: "en" }), body: new FakeElement("body"), activeElement: null,
    createElement: (tag) => new FakeElement(tag), createTextNode: (text) => text,
    getElementById: (id) => (id === "tooltip" ? tooltip : null), querySelector: () => null, querySelectorAll: () => [],
    addEventListener: (type, fn) => { (heard[type] ||= []).push(fn); }, removeEventListener() {} },
});

const JS = "../../boorulab/gui/static/js";
const { App } = await import(`${JS}/core/app.js`);
const { coreExtension } = await import(`${JS}/core.js`);
const { installShortcuts, menuBar } = await import(`${JS}/core/menu.js`);
const { installTooltips } = await import(`${JS}/core/tooltip.js`);
const { registerEmbedding } = await import(`${JS}/embed.js`);

/** The app with everything it comes with, in a browser that says it is `platform`'s and by `vendor`. */
function started(platform, vendor = "") {
  Object.defineProperty(globalThis, "navigator", { value: { platform, vendor }, configurable: true });
  for (const type of Object.keys(heard)) delete heard[type];
  document.body.childNodes = [];
  const app = new App();
  app.store.set({ settings: {} });
  app.use(coreExtension, { id: "core", source: "built-in" });
  assert.deepEqual(app.extensions.map((e) => e.error).filter(Boolean), []);
  return app;
}

/** The keys a menu shows, by entry, its submenus' too: {"Undo": "Ctrl+Z", …}. */
function keysIn(app, title) {
  const bar = menuBar(app);
  bar.childNodes.find((button) => button.textContent === title).hear("click");
  const menu = document.body.childNodes.at(-1);
  for (const entry of menu.all().filter((el) => el.is("menu-entry"))) entry.hear("pointerenter");
  return Object.fromEntries(menu.all().filter((el) => el.is("menu-entry"))
    .map((entry) => ["menu-label", "menu-shortcut"].map((name) => entry.childNodes.find((part) => part.is(name)).textContent))
    .filter(([, key]) => key && key !== "›"));
}

const press = (key, code, keyCode, mods) => {
  const event = { key, code, keyCode, ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, target: null, ...mods,
    defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
  for (const fn of heard.keydown) fn(event);
};

test("menus and their submenus show a Mac's keys on a Mac, and no others", () => {
  const app = started("MacIntel");
  const edit = keysIn(app, "Edit");
  assert.deepEqual([edit.Undo, edit["Redo search change"], edit["Pick none"]], ["⌘Z", "⇧⌘Z", "Esc"]);
  const view = keysIn(app, "View");
  assert.deepEqual([view["Search bar"], view["Right panels"], view.Browse, view.Curate], ["⇧⌘F", "⌥⌘B", "⌥1", "⌥2"]);
  const other = started("Win32");
  assert.equal(keysIn(other, "Edit")["Redo search change"], "Ctrl+Y");
  const there = keysIn(other, "View");
  assert.deepEqual([there["Right panels"], there.Browse], ["Ctrl+Alt+B", "Alt+1"]);
  for (const title of ["File", "Edit", "View", "Search", "Help"]) {
    const written = Object.values(keysIn(started("MacIntel"), title));
    assert.deepEqual(written.filter((key) => /Ctrl|Alt|Shift/.test(key)), [], title);
  }
});

test("no menu on a Mac shows a key that the browser keeps for itself, and the key shown works", () => {
  for (const [vendor, shown, held] of [["Apple Computer, Inc.", "⌃,", "ctrlKey"], ["Google Inc.", "⌘,", "metaKey"]]) {
    assert.equal(keysIn(started("MacIntel", vendor), "File")["Settings…"], shown, vendor);
    const app = started("MacIntel", vendor); // with no menu open, which would take the key
    let opened = 0;
    app.command("app.settings").run = () => { opened += 1; };
    installShortcuts(app);
    press(",", "Comma", 188, { [held]: true });
    assert.equal(opened, 1, vendor);
  }
  for (const title of ["File", "Edit", "View", "Search", "Help"]) {
    const written = Object.values(keysIn(started("MacIntel", "Apple Computer, Inc."), title));
    assert.deepEqual(written.filter((key) => /⌘[,HMNQTW]$/.test(key)), [], title);
  }
});

test("a tooltip shows its control's key the same way", () => {
  for (const [platform, shown] of [["MacIntel", "⌥1"], ["Win32", "Alt+1"]]) {
    installTooltips(started(platform));
    const button = new FakeElement("button");
    Object.assign(button.dataset, { tip: "For looking around", tipKbd: "Alt+1" });
    for (const fn of heard.pointerover) fn({ target: button });
    due();
    assert.deepEqual(tooltip.all().filter((el) => el.tag === "kbd").map((el) => el.textContent), [shown], platform);
  }
});

test("both of redo's keys redo, a Mac's own first there", () => {
  for (const [platform, keys, main] of [["MacIntel", ["Ctrl+Shift+Z", "Ctrl+Y"], "metaKey"],
    ["Win32", ["Ctrl+Y", "Ctrl+Shift+Z"], "ctrlKey"]]) {
    const app = started(platform);
    let redone = 0;
    app.qc = { canRedo: true, redo: () => { redone += 1; } };
    app.store.set({ screen: "workbench" });
    installShortcuts(app);
    assert.deepEqual(app.keysFor("edit.redo"), keys, platform);
    press(platform === "Win32" ? "Z" : "z", "KeyZ", 90, { [main]: true, shiftKey: true });
    assert.equal(redone, 1, platform);
    press("y", "KeyY", 89, { [main]: true });
    assert.equal(redone, 2, platform);
  }
});

/** The app as its page starts it, inside `parent`'s page or (null) in a tab of its own. */
function shownIn(parent, platform) {
  window.parent = parent || window;
  globalThis.location = { search: parent ? "?embed=http%3A%2F%2F127.0.0.1%3A8188" : "" };
  const app = started(platform);
  registerEmbedding(app);
  installShortcuts(app);
  return app;
}

test("in ComfyUI's sidebar, the key that shows it hides it while the app has the keyboard", (t) => {
  const sent = [];
  const told = () => sent.splice(0);
  const comfy = { postMessage: (message, origin) => sent.push([message, origin]) };
  const HIDE = [[{ source: "boorulab", type: "hide" }, "http://127.0.0.1:8188"]];
  const box = new FakeElement("input");
  box.closest = (selector) => (selector.includes("input") ? box : null);
  t.after(() => { document.querySelector = () => null; });
  for (const [platform, key, inBox] of [["MacIntel", "∫", []], ["Win32", "b", HIDE]]) {
    document.querySelector = () => null;
    const app = shownIn(comfy, platform);
    press(key, "KeyB", 66, { altKey: true });
    assert.deepEqual(told(), HIDE, platform);
    press(key, "KeyB", 66, { altKey: true, target: box });
    assert.deepEqual(told(), inBox, `${platform}: in a text box, a Mac's Option types`);
    document.querySelector = (selector) => (selector === ".scrim" ? box : null);
    press(key, "KeyB", 66, { altKey: true });
    assert.deepEqual(told(), HIDE, `${platform}: with a dialog open, which stays as it is`);
    app.settings.keys = { "view.comfyui-sidebar": ["Alt+X"] };
    press(key, "KeyB", 66, { altKey: true });
    assert.deepEqual(told(), [], `${platform}: given another key`);
  }
  document.querySelector = () => null;
  const alone = shownIn(null, "Win32");
  press("b", "KeyB", 66, { altKey: true });
  assert.deepEqual([told(), alone.command("view.comfyui-sidebar")], [[], null], "in a tab of its own there is nothing to hide");
});
