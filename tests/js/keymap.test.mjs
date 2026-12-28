// Keyboard shortcuts: one spelling per key, and who wins one -- yours over an
// extension's, an extension's over the app's; menu entries and layouts are commands
// too; the search box's suggestions merge by order.
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.document = { querySelector: () => null };

const { normalize, eventKey, resolveKeymap, showKey } = await import("../../boorulab/gui/static/js/core/keymap.js");
const { App } = await import("../../boorulab/gui/static/js/core/app.js");
const { mergeSuggestions } = await import("../../boorulab/gui/static/js/workbench/suggestions.js");

test("keys are spelled one way", () => {
  assert.equal(normalize("shift+ctrl+f"), "Ctrl+Shift+F");
  assert.equal(normalize("cmd+k"), "Ctrl+K");
  assert.equal(normalize("esc"), "Escape");
  assert.equal(normalize("f2"), "F2");
  assert.equal(normalize("Ctrl++"), "Ctrl++");
  assert.equal(normalize("alt+1"), "Alt+1");
  assert.equal(normalize(""), "");
  const press = (key, mods = {}) => eventKey({ key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...mods });
  assert.equal(press("f", { ctrlKey: true, shiftKey: true }), "Ctrl+Shift+F");
  assert.equal(press("F", { shiftKey: true }), "Shift+F");
  assert.equal(press("?", { shiftKey: true }), "?");  // Shift is in the character
  assert.equal(press("/"), "/");
  assert.equal(press("k", { metaKey: true }), "Ctrl+K");
  assert.equal(press(" "), "Space");
  assert.equal(press("Shift", { shiftKey: true }), "");
});

test("yours win over an extension's, an extension's over the app's", () => {
  const commands = [
    { id: "search.focus", owner: "core", shortcut: "/" },
    { id: "edit.undo", owner: "core", shortcut: "Ctrl+Z" },
    { id: "palette", owner: "ext", shortcut: "ctrl+k" },
    { id: "jump", owner: "ext", shortcut: "/" },
  ];
  let map = resolveKeymap(commands);
  assert.equal(map.byKey.get("/").command, "jump");
  assert.deepEqual(map.byKey.get("/").shadowed, [{ command: "search.focus", owner: "core" }]);
  assert.deepEqual(map.byCommand.get("palette"), ["Ctrl+K"]);
  assert.equal(map.byCommand.get("search.focus"), undefined);

  // Yours: a command's keys replaced, and a key taken back from the extension.
  map = resolveKeymap(commands, [], { "search.focus": ["/", "Ctrl+K"], "edit.undo": [] });
  assert.deepEqual(map.byCommand.get("search.focus"), ["/", "Ctrl+K"]);
  assert.equal(map.byKey.get("Ctrl+K").mine, true);
  assert.equal(map.byCommand.get("palette"), undefined);
  assert.equal(map.byCommand.get("edit.undo"), undefined);
  assert.equal(map.byKey.get("Ctrl+Z"), undefined);

  // An extension's binding adds a key, or takes one away.
  map = resolveKeymap(commands, [{ key: "Ctrl+Shift+Z", command: "edit.undo", owner: "ext" },
    { key: "Ctrl+Z", command: null, owner: "ext" }]);
  assert.deepEqual(map.byCommand.get("edit.undo"), ["Ctrl+Shift+Z"]);
  assert.equal(map.byKey.get("Ctrl+Z").command, null);
});

test("a key you gave to a command that isn't here is still another's", () => {
  // ComfyUI's sidebar has a command of its own, and shares your keys with the app in a tab.
  const commands = [{ id: "view.left-panels", owner: "core", shortcut: "Ctrl+B" }];
  const map = resolveKeymap(commands, [], { "view.comfyui-sidebar": ["Ctrl+B"] });
  assert.equal(map.byKey.get("Ctrl+B").command, "view.left-panels");
  assert.deepEqual([...map.byCommand.keys()], ["view.left-panels"]);
});

test("of two extensions, the one added later wins", () => {
  const map = resolveKeymap([{ id: "a", owner: "x", shortcut: "F9" }, { id: "b", owner: "y", shortcut: "F9" }]);
  assert.equal(map.byKey.get("F9").command, "b");
});

test("the app's commands, menu entries and layouts share one keymap", () => {
  const app = new App();
  app.use({ setup: (a) => {
    a.registerCommand({ id: "search.focus", label: "Focus", shortcut: "/", run: () => "core" });
    a.registerMenuItem({ menu: "search", id: "search.focus", command: "search.focus" });
    a.registerLayout({ id: "browse", label: "Browse", shortcut: "Alt+1", docks: {} });
  } }, { id: "core", source: "built-in" });
  app.use({ setup: (a) => {
    a.registerMenuItem({ menu: "tools", id: "palette", label: "Palette", shortcut: "Ctrl+K", run: () => "ext" });
    a.registerKeybinding({ key: "Alt+1", command: "search.focus" });
    a.registerSuggester({ id: "painters", order: 15, suggest: () => [] });
  } }, { id: "ext", source: "x" });
  assert.deepEqual(app.commands().map((c) => c.id), ["search.focus", "menu:palette", "layout.browse"]);
  assert.deepEqual(app.keysFor("search.focus"), ["/", "Alt+1"]);
  assert.deepEqual(app.keysFor("layout.browse"), []);
  assert.deepEqual(app.keysFor("menu:palette"), ["Ctrl+K"]);
  assert.deepEqual(app.extensions[1].contributed, { menuItems: ["palette"], keybindings: ["Alt+1 search.focus"],
    suggesters: ["painters"] });
  app.store.set({ settings: { keys: { "layout.browse": ["Alt+1"] } } });
  assert.deepEqual(app.keysFor("layout.browse"), ["Alt+1"]);
  assert.deepEqual(app.keysFor("search.focus"), ["/"]);
  assert.equal(app.command("menu:palette").run(), "ext");
});

test("suggestions merge by order, each name once", () => {
  const server = [{ name: "mine", order: 10 }, { name: "rating:", order: 20 }, { name: "river", order: 30 }];
  const local = [{ name: "painter", order: 15 }, { name: "river", order: 15 }];
  assert.deepEqual(mergeSuggestions([server, local], 10).map((x) => x.name), ["mine", "painter", "river", "rating:"]);
  assert.deepEqual(mergeSuggestions([server, local], 2).map((x) => x.name), ["mine", "painter"]);
});

test("a scoped command's keys meet only its scope's; a command may have several", () => {
  assert.equal(normalize("+"), "+");
  const map = resolveKeymap([
    { id: "layout.browse", owner: "core", shortcut: "1" },
    { id: "lightbox.original", owner: "core", scope: "lightbox", shortcut: "1" },
    { id: "lightbox.zoom-in", owner: "core", scope: "lightbox", shortcut: ["+", "="] },
  ], [], { "lightbox.zoom-in": ["=", "Ctrl+Up"] });
  assert.equal(map.byKey.get("1").command, "layout.browse");
  assert.deepEqual(map.byKey.get("lightbox:1"), { key: "1", command: "lightbox.original", owner: "core",
    mine: false, shadowed: [] });
  assert.deepEqual(map.byCommand.get("lightbox.zoom-in"), ["=", "Ctrl+ArrowUp"]);
  assert.equal(map.byKey.get("lightbox:+"), undefined);
});

test("a command an action names works only when the action's button would", () => {
  // Ctrl+S and File > Save posts… stayed on while several databases were searched, where
  // Save… was greyed out: the command checked for results, the button for one database.
  const app = new App();
  let several = false;
  app.use({ setup: (a) => {
    a.registerCommand({ id: "file.save", label: "Save posts…", shortcut: "Ctrl+S", run() {},
      enabled: (x) => !!x.store.get("count") });
    a.registerAction({ id: "save", label: "Save…", command: "file.save", run() {},
      enabled: () => !several });
    a.registerCommand({ id: "file.other", label: "Other", run() {} });
  } }, { id: "core", source: "built-in" });
  app.store.set({ count: 3 });
  assert.equal(app.command("file.save").enabled(app), true);
  several = true;
  assert.equal(app.command("file.save").enabled(app), false, "the button is off, so the key is too");
  several = false;
  app.store.set({ count: 0 });
  assert.equal(app.command("file.save").enabled(app), false, "the command's own check still holds");
  assert.equal(app.command("file.other").enabled, undefined, "a command no action names is as registered");
  assert.equal(app.commands().filter((c) => c.id === "file.save").length, 1);
});

test("a command that's off says why: its own reason first, then its button's", async () => {
  const { whyOff } = await import("../../boorulab/gui/static/js/core/menu.js");
  const app = new App();
  let several = false;
  app.use({ setup: (a) => {
    a.registerCommand({ id: "file.save", label: "Save posts…", run() {},
      enabled: (x) => !!x.store.get("count"), why: () => "Nothing to save yet." });
    a.registerAction({ id: "save", label: "Save…", command: "file.save", run() {},
      enabled: () => !several, why: () => (several ? "One site at a time." : null) });
    a.registerCommand({ id: "file.quiet", label: "Quiet", enabled: () => false, run() {} });
  } }, { id: "core", source: "built-in" });
  app.store.set({ count: 0 });
  assert.equal(whyOff(app, app.command("file.save")), "Nothing to save yet.");
  app.store.set({ count: 3 });
  several = true;
  assert.equal(whyOff(app, app.command("file.save")), "One site at a time.");
  several = false;
  assert.equal(app.command("file.save").why(app), null, "on, so nothing to explain");
  assert.equal(whyOff(app, app.command("file.quiet")), "“Quiet” isn't available right now.",
    "a command with no reason of its own is still named");
});

test("screens, views, panels and actions are commands, an extension's too", () => {
  const app = new App();
  app.use({ setup: (a) => {
    a.registerScreen({ id: "tags", label: "Tags", render() {} });
    a.registerView({ id: "grid", label: "Grid", render() {} });
    a.registerPanel({ id: "funnel", title: "Funnel", render() {} });
    a.registerAction({ id: "save", label: "Save…", command: "file.save", run() {} });
    a.registerAction({ id: "copy", label: "Copy as…", enabled: () => true, run: (_, anchor) => anchor });
  } }, { id: "core", source: "built-in" });
  app.use({ setup: (a) => a.registerAction({ id: "send", label: "Send", shown: () => false, run() {} }) },
    { id: "ext", source: "x" });
  const ids = app.commands().map((c) => c.id);
  assert.deepEqual(ids, ["screen.tags", "results.grid", "panel.funnel", "action.copy", "action.send"]);
  assert.equal(app.command("panel.funnel").label, "Show or hide the Funnel panel");
  assert.equal(app.command("action.send").owner, "ext");
  assert.equal(app.command("action.send").enabled(app), false);
  assert.equal(app.command("action.copy").enabled(app), true);
});

/** What `run` gives on a computer whose browser says it is `platform`. */
function on(platform, run) {
  const before = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  Object.defineProperty(globalThis, "navigator", { value: { platform }, configurable: true });
  try { return run(); } finally {
    if (before) Object.defineProperty(globalThis, "navigator", before); else delete globalThis.navigator;
  }
}
const pressed = (key, code, mods = {}) => ({ key, code, keyCode: 0, ctrlKey: false, metaKey: false, altKey: false,
  shiftKey: false, ...mods });

test("on a Mac, Option's keys are the letters on them, not what Option types", () => on("MacIntel", () => {
  assert.equal(eventKey(pressed("∫", "KeyB", { keyCode: 66, metaKey: true, altKey: true })), "Ctrl+Alt+B");
  assert.equal(eventKey(pressed("b", "KeyB", { keyCode: 66, ctrlKey: true, altKey: true })), "Ctrl+Alt+B");
  assert.equal(eventKey(pressed("¡", "Digit1", { keyCode: 49, altKey: true })), "Alt+1");
  assert.equal(eventKey(pressed("Ï", "KeyF", { keyCode: 70, metaKey: true, altKey: true, shiftKey: true })), "Ctrl+Alt+Shift+F");
  // The letter printed on the key where the layout moves it, and its place for a dead key.
  assert.equal(eventKey(pressed("Ω", "KeyY", { keyCode: 90, altKey: true })), "Alt+Z");
  assert.equal(eventKey(pressed("Dead", "KeyE", { keyCode: 229, altKey: true })), "Alt+E");
  // A sign is read from where it is; one that Option leaves alone, as with Control, is itself.
  assert.equal(eventKey(pressed("÷", "Slash", { keyCode: 191, altKey: true })), "Alt+/");
  assert.equal(eventKey(pressed("≤", "Comma", { keyCode: 188, metaKey: true, altKey: true })), "Ctrl+Alt+,");
  assert.equal(eventKey(pressed("\u00a0", "Space", { keyCode: 32, altKey: true })), "Alt+Space");
  assert.equal(eventKey(pressed("-", "Slash", { keyCode: 189, ctrlKey: true, altKey: true })), "Ctrl+Alt+-");
  assert.equal(eventKey(pressed("≤", "KeyW", { keyCode: 188, altKey: true })), "Alt+,"); // Dvorak's comma
  // Firefox's own codes for three signs, where a US keyboard has others: a French ;, Dvorak's = and a German -.
  for (const [typed, code, keyCode, sign] of [["…", "Comma", 59, ";"], ["≠", "BracketRight", 61, "="], ["–", "Slash", 173, "-"]]) {
    assert.equal(eventKey(pressed(typed, code, { keyCode, altKey: true })), `Alt+${sign}`);
  }
  assert.equal(eventKey(pressed("Dead", "Backquote", { keyCode: 229, altKey: true })), "Alt+`");
  assert.equal(eventKey(pressed("|", "Digit7", { keyCode: 55, altKey: true })), "Alt+7");
  // What Safari sends on other keyboards (macOS 15.6): its keyCode is that of the sign Option types, or of
  // the quote on a French 3. Chrome does the same but for digits, Firefox never.
  for (const [keyboard, want, typed, code, keyCode, mods] of [
    ["Spanish", "Alt+1", "|", "Digit1", 220], ["Czech", "Alt+1", "`", "Digit1", 192],
    ["Turkish", "Alt+1", ">", "Digit1", 190], ["Italian", "Alt+2", "“", "Digit2", 222],
    ["French", "Alt+3", "“", "Digit3", 222], ["German", "Alt+7", "|", "Digit7", 220],
    ["Croatian", "Alt+B", "{", "KeyB", 219], ["French", "Alt+Shift+L", "|", "KeyL", 220, { shiftKey: true }],
    ["US", "Ctrl+Alt+N", "~", "KeyN", 192, { metaKey: true }], ["German", "Alt+L", "@", "KeyL", 76],
    ["Dvorak", "Alt+'", "æ", "KeyQ", 222], ["Dvorak", "Ctrl+Alt+'", "'", "KeyQ", 222, { ctrlKey: true }],
  ]) assert.equal(eventKey(pressed(typed, code, { keyCode, altKey: true, ...mods })), want, `${keyboard}: ${want}`);
  // Keys that type nothing, and keys without Option, are as they were.
  assert.equal(eventKey(pressed("ArrowLeft", "ArrowLeft", { keyCode: 37, altKey: true })), "Alt+ArrowLeft");
  assert.equal(eventKey(pressed("z", "KeyZ", { keyCode: 90, metaKey: true, shiftKey: true })), "Ctrl+Shift+Z");
}));

test("elsewhere a key is what it types", () => on("Win32", () => {
  assert.equal(eventKey(pressed("∫", "KeyB", { keyCode: 66, altKey: true })), "Alt+∫");
  assert.equal(showKey("Ctrl+Alt+B"), "Ctrl+Alt+B");
}));

test("keys are shown as the computer's own menus write them", () => on("MacIntel", () => {
  assert.equal(showKey("Ctrl+Alt+B"), "⌥⌘B");
  assert.equal(showKey("Ctrl+Shift+F"), "⇧⌘F");
  assert.equal(showKey("Ctrl++"), "⌘+");
  assert.equal(showKey("Alt+1"), "⌥1");
  assert.equal(showKey("Shift+F1"), "⇧F1");
  assert.deepEqual(["Alt+ArrowLeft", "Enter", "esc"].map(showKey), ["⌥←", "↩", "Esc"]);
  assert.deepEqual(["F2", "/", "+", "", undefined].map(showKey), ["F2", "/", "+", "", ""]);
  // Kept by the browser under Command, so shown with Control, which the app reads the same.
  for (const [vendor, settings] of [["Apple Computer, Inc.", "⌃,"], ["Google Inc.", "⌘,"], ["", "⌘,"]]) {
    Object.defineProperty(globalThis, "navigator", { value: { platform: "MacIntel", vendor }, configurable: true });
    assert.deepEqual(["Ctrl+,", "Ctrl+T", "Ctrl+Alt+Shift+W", "Ctrl+S", "T"].map(showKey), [settings, "⌃T", "⌃⌥⇧W", "⌘S", "T"], vendor);
  }
}));
