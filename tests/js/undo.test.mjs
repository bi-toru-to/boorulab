// Ctrl+Z does what the newest notice's Undo does, or takes back the last change to the search
// where that is newer. The search is undone on the Workbench alone, where it can be seen.
import { test } from "node:test";
import assert from "node:assert/strict";
import { Undos, canRedo, canUndo, undo, undoOverDialog } from "../../boorulab/gui/static/js/core/undo.js";

function open(screen = "workbench") {
  let clock = 0;
  const did = [];
  const app = {
    undos: new Undos((err) => did.push(err.message), () => ++clock),
    store: { get: () => app.screen },
    qc: { canUndo: false, canRedo: false, changedAt: 0, undo: () => did.push("search") },
    screen,
  };
  const offer = (name, more = {}) => {
    const made = app.undos.add({ run: async () => { did.push(name); return more.answer; }, ...more });
    made.close = () => { did.push(`closed ${name}`); app.undos.gone(made); };
    return made;
  };
  const search = () => { app.qc.canUndo = true; app.qc.changedAt = ++clock; };
  return { app, did, offer, search };
}

test("nothing to undo", () => {
  const { app, did } = open();
  assert.equal(canUndo(app), false);
  undo(app);
  assert.deepEqual(did, []);
});

test("the newest first, a notice's or the search's, and each notice's once", async () => {
  const { app, did, offer, search } = open();
  offer("one");
  search();
  offer("two");
  await undo(app);
  assert.deepEqual(did, ["closed two", "two"]);
  undo(app);
  assert.deepEqual(did.splice(0), ["closed two", "two", "search"]);
  app.qc.canUndo = false;
  await undo(app);
  assert.deepEqual(did, ["closed one", "one"]);
  assert.equal(canUndo(app), false);
});

test("the search is undone and redone only where it shows", () => {
  const { app, search } = open("collections");
  search();
  app.qc.canRedo = true;
  assert.deepEqual([canUndo(app), canRedo(app)], [false, false]);
  app.screen = "workbench";
  assert.deepEqual([canUndo(app), canRedo(app)], [true, true]);
});

test("a notice that went takes its undoing with it, unless that lasts, and only where it does", async () => {
  const { app, did, offer } = open("collections");
  app.undos.gone(offer("kept until its notice goes"));
  assert.equal(canUndo(app), false);
  app.undos.gone(offer("rename", { lasting: () => app.screen === "collections" }));
  app.screen = "workbench";
  assert.equal(canUndo(app), false);
  app.screen = "collections";
  await undo(app);
  assert.deepEqual(did, ["closed rename", "rename"]);
  assert.equal(canUndo(app), false);
});

test("one too late takes along the lasting ones of the same thing, and no others", async () => {
  const { app, did, offer } = open("collections");
  const lasting = () => true;
  offer("shown");
  app.undos.gone(offer("another collection's", { lasting, about: "b" }));
  app.undos.gone(offer("first", { lasting, about: "a" }));
  app.undos.gone(offer("second", { lasting, about: "a", answer: false }));
  await undo(app);
  assert.deepEqual(did.splice(0), ["closed second", "second"]);
  await undo(app);
  await undo(app);
  assert.deepEqual(did, ["closed another collection's", "another collection's", "closed shown", "shown"]);
  assert.equal(canUndo(app), false);
});

test("one refused for now can be tried again, in its place", async () => {
  const { app, did } = open("collections");
  let answer = null;
  const lasting = () => true;
  app.undos.add({ lasting, about: "a", run: async () => { did.push("first"); return answer; } });
  app.undos.add({ lasting, about: "a", run: async () => { did.push("second"); return answer; } });
  await undo(app);
  await undo(app);
  assert.deepEqual(did.splice(0), ["second", "second"]);
  answer = true;
  await undo(app);
  await undo(app);
  assert.deepEqual(did, ["second", "first"]);
  assert.equal(canUndo(app), false);
});

test("over a dialog, only what a notice on the screen offers", async () => {
  const { app, did, offer, search } = open();
  app.undos.gone(offer("gone", { lasting: () => true }));
  search();
  assert.equal(undoOverDialog(app), null);
  offer("shown");
  search();
  await undoOverDialog(app)();
  assert.deepEqual(did, ["closed shown", "shown"]);
});

test("the key: a dialog has it, but for a command that says what it does over one", async () => {
  const { installShortcuts } = await import("../../boorulab/gui/static/js/core/menu.js");
  let dialog = {}, press, over = null;
  const did = [];
  globalThis.document = { querySelector: () => dialog, addEventListener: (_, fn) => { press = fn; } };
  const command = { id: "edit.undo", run: () => did.push("run"), overDialog: () => over };
  installShortcuts({ keymap: () => ({ byKey: new Map([["Ctrl+Z", { command: "edit.undo" }]]) }), command: () => command });
  const key = (typing = false) => {
    let taken = false;
    press({ key: "z", ctrlKey: true, target: { closest: () => (typing ? {} : null) }, preventDefault: () => { taken = true; } });
    return taken;
  };
  assert.equal(key(), false);
  over = () => did.push("over");
  assert.equal(key(true), false, "a text field's own");
  assert.equal(key(), true);
  dialog = null;
  assert.equal(key(), true);
  assert.deepEqual(did, ["over", "run"]);
});

test("a text field keeps its own redo and, on a Mac, what Option types", async () => {
  const { installShortcuts } = await import("../../boorulab/gui/static/js/core/menu.js");
  let press;
  const did = [];
  globalThis.document = { querySelector: () => null, addEventListener: (_, fn) => { press = fn; } };
  const keys = ["Ctrl+Shift+Z", "Alt+1", "Ctrl+Alt+B"];
  installShortcuts({ keymap: () => ({ byKey: new Map(keys.map((key) => [key, { command: key }])) }),
    command: (id) => ({ id, run: () => did.push(id) }) });
  const send = (event, typing) => press({ target: { closest: () => (typing ? {} : null) }, preventDefault() {}, ...event });
  const events = [{ key: "Z", code: "KeyZ", keyCode: 90, metaKey: true, shiftKey: true },
    { key: "¡", code: "Digit1", keyCode: 49, altKey: true }, { key: "∫", code: "KeyB", keyCode: 66, metaKey: true, altKey: true }];
  const before = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  Object.defineProperty(globalThis, "navigator", { value: { platform: "MacIntel" }, configurable: true });
  try {
    for (const event of events) send(event, true);
    assert.deepEqual(did.splice(0), ["Ctrl+Alt+B"]);
    for (const event of events) send(event, false);
    assert.deepEqual(did, keys);
  } finally {
    if (before) Object.defineProperty(globalThis, "navigator", before); else delete globalThis.navigator;
  }
});

test("pressed twice, the second waits for the first, and one that fails stops nothing", async () => {
  const { app, did } = open("collections");
  let finish;
  app.undos.add({ run: async () => { did.push("older"); } });
  app.undos.add({ run: () => new Promise((resolve, reject) => { did.push("newer"); finish = reject; }) });
  undo(app);
  const both = undo(app);
  await new Promise((resolve) => setTimeout(resolve));
  assert.deepEqual(did, ["newer"]);
  finish(new Error("no"));
  await both;
  assert.deepEqual(did, ["newer", "no", "older"]);
});
