// Settings > Keyboard draws its list again at every key set. A long key makes its column wider
// and the rows above take another line, so the list is scrolled by as much: the command whose
// key was set stays under the pointer. And one button at a time says it waits for keys.
import { test } from "node:test";
import assert from "node:assert/strict";

class FakeElement {
  constructor(tag) { Object.assign(this, { tag, dataset: {}, attrs: {}, childNodes: [], listeners: {}, isConnected: true,
    classList: { add() {} } }); }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  append(...children) { this.childNodes.push(...children); }
  replaceChildren(...children) { this.childNodes = children; }
  get textContent() { return this.childNodes.map((c) => c.textContent ?? c).join(""); }
  set textContent(text) { this.childNodes = [text]; }
  click() { for (const fn of this.listeners.click) fn(); }
  closest() { return null; }
  getBoundingClientRect() { return { top: 0 }; }
  all() { return this.childNodes.flatMap((c) => (c instanceof FakeElement ? [c, ...c.all()] : [])); }
  querySelectorAll(tag) { return this.all().filter((c) => c.tag === tag); }
}
// Keys are shown as this computer writes them: here, as on Windows, wherever the tests run.
Object.defineProperty(globalThis, "navigator", { value: { platform: "Win32" }, configurable: true });
const pressed = new Set(); // what listens for the keys asked for
Object.assign(globalThis, {
  Node: FakeElement,
  window: { addEventListener: (name, fn) => pressed.add(fn), removeEventListener: (name, fn) => pressed.delete(fn) },
  document: { documentElement: { lang: "en" }, createElement: (tag) => new FakeElement(tag), createTextNode: (text) => text },
});
const { inPlace, keyboardSection } = await import("../../boorulab/gui/static/js/keyboard.js");

/** A list scrolled to 500, with the row `from` pixels from the window's top until the change. */
const list = (from, to) => {
  const pane = { scrollTop: 500 };
  let at = from;
  const row = () => (at === null ? undefined : { getBoundingClientRect: () => ({ top: at }) });
  return { pane, row, change: () => { at = to; } };
};

test("a row that a change moves is scrolled back to where it was", () => {
  const { pane, row, change } = list(423, 470);
  inPlace(pane, row, change);
  assert.equal(pane.scrollTop, 547, "47 pixels further down the list");
  const up = list(423, 412);
  inPlace(up.pane, up.row, up.change);
  assert.equal(up.pane.scrollTop, 489);
});

test("with nothing to hold, or nothing to scroll, only the change is made", () => {
  for (const [from, to] of [[null, 80], [80, null], [80, 80]]) {
    const { pane, row, change } = list(from, to);
    inPlace(pane, row, change);
    assert.equal(pane.scrollTop, 500);
  }
  let made = false;
  inPlace(null, () => undefined, () => { made = true; });
  assert.ok(made);
});

test("a second button asked for keys takes the first one's place", () => {
  const commands = [{ id: "view.grid", label: "Grid" }, { id: "view.table", label: "Table" }];
  const box = keyboardSection({ settings: {}, commands: () => commands, command: () => null, extensions: [],
    keymap: () => ({ byKey: new Map(), byCommand: new Map([["view.grid", ["Ctrl+Shift+G"]]]) }) });
  const keys = () => box.all().filter((el) => /^(Alternate key|Key) for/.test(el.attrs["aria-label"]));
  const says = () => keys().map((el) => el.textContent);
  const before = ["Ctrl+Shift+G", "Set…", "Set…", "Set…"];
  assert.deepEqual(says(), before);
  for (const i of [0, 1, 3, 3]) {
    keys()[i].click();
    assert.deepEqual(says(), before.map((text, n) => (n === i ? "Press keys…" : text)));
    assert.equal(pressed.size, 1, "and one listens");
  }
  for (const fn of [...pressed]) fn({ key: "Escape", preventDefault() {}, stopPropagation() {} });
  assert.deepEqual(says(), before);
  assert.equal(pressed.size, 0);
});
