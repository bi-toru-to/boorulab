// Escape backs out of what is open: with nothing to back out of it does nothing and says
// nothing, and the Escape that leaves help mode does only that.
import { test } from "node:test";
import assert from "node:assert/strict";

const listeners = {};
const tooltipBox = { hidden: true, classList: { toggle() {} }, style: { setProperty() {} } };
globalThis.document = {
  documentElement: { lang: "en" },
  body: { classList: { toggle() {} } },
  getElementById: (id) => (id === "tooltip" ? tooltipBox : null),
  querySelector: () => null,
  addEventListener: (type, fn) => (listeners[type] ||= []).push(fn),
};

const { App } = await import("../../boorulab/gui/static/js/core/app.js");
const { installTooltips, setHelpMode } = await import("../../boorulab/gui/static/js/core/tooltip.js");
const { installShortcuts } = await import("../../boorulab/gui/static/js/core/menu.js");

let picked = 0;
let ran = [];
const app = new App();
app.use({ setup: (a) => {
  a.registerCommand({ id: "edit.pick-none", label: "Pick none", shortcut: "Escape",
    enabled: () => picked > 0, run: () => { ran.push("pick-none"); picked = 0; } });
  a.registerCommand({ id: "file.save", label: "Save posts…", shortcut: "Ctrl+S",
    enabled: () => false, run: () => ran.push("save") });
} }, { id: "core", source: "built-in" });
const toasts = [];
app.toast = (message) => { toasts.push(message); return { close() {} }; };
// As the page installs them: the tooltips (and help mode) first, then the shortcuts.
installTooltips(app);
installShortcuts(app);

function press(key, { ctrl = false } = {}) {
  const event = {
    key, ctrlKey: ctrl, altKey: false, shiftKey: false, metaKey: false, target: null,
    defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
  };
  for (const fn of listeners.keydown) fn(event);
  return event;
}

function reset() { picked = 0; ran = []; toasts.length = 0; if (app.helpMode) setHelpMode(app, false); toasts.length = 0; }

test("Escape with nothing picked does nothing, and says nothing", () => {
  reset();
  const event = press("Escape");
  assert.deepEqual(toasts, []);
  assert.deepEqual(ran, []);
  assert.equal(event.defaultPrevented, false, "still free for the browser");
});

test("Escape with posts picked picks none", () => {
  reset();
  picked = 3;
  press("Escape");
  assert.deepEqual(ran, ["pick-none"]);
  assert.deepEqual(toasts, []);
});

test("the Escape that leaves help mode only leaves help mode", () => {
  for (const before of [0, 3]) {
    reset();
    picked = before;
    setHelpMode(app, true);
    toasts.length = 0; // help mode's own tip
    press("Escape");
    assert.equal(app.helpMode, false);
    assert.deepEqual(toasts, [], "no “isn't available” after it");
    assert.deepEqual(ran, [], "and the picked posts stay picked");
    assert.equal(picked, before);
  }
});

test("any other key whose command is off still says why", () => {
  reset();
  press("s", { ctrl: true });
  assert.deepEqual(ran, []);
  assert.deepEqual(toasts, ["“Save posts…” isn't available right now."]);
});
