// In a narrow window the Workbench's side panels are drawers over the results: a button
// a side, one open at a time, Escape closes and gives the focus back.
import { test } from "node:test";
import assert from "node:assert/strict";

let focused = null;
class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.attrs = {};
    this.dataset = {};
    this.children = [];
    this.listeners = {};
    this.id = "";
    const names = new Set();
    this.classList = { add: (n) => names.add(n), contains: (n) => names.has(n),
      toggle: (n, on) => (on ? names.add(n) : names.delete(n)) };
  }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  append(child) { this.children.push(child); }
  focus() { focused = this; this.expandedWhenFocused = this.attrs["aria-expanded"]; }
  click() { for (const fn of this.listeners.click || []) fn(); }
}
const keys = new Set();
let inFront = null; // what is open over the page: a dialog, a term's editor, a menu or the suggestions
globalThis.Node = FakeElement;
globalThis.document = {
  querySelector: (what) => (what.split(", ").includes(inFront) ? new FakeElement("div") : null),
  documentElement: { lang: "en" },
  createElement: (tag) => new FakeElement(tag),
  createTextNode: (text) => text,
  addEventListener: (name, fn) => keys.add(fn),
  removeEventListener: (name, fn) => keys.delete(fn),
};
/** A key pressed anywhere; true when something took it for itself. */
function press(key) {
  let taken = false;
  for (const fn of [...keys]) fn({ key, stopPropagation: () => { taken = true; }, preventDefault: () => {} });
  return taken;
}

const { drawers } = await import("../../boorulab/gui/static/js/workbench/workbench.js");

function workbench({ narrow = true } = {}) {
  keys.clear(); // each test has the page to itself
  const root = new FakeElement("div");
  const docks = { left: new FakeElement("aside"), right: new FakeElement("aside") };
  const frames = [];
  const side = drawers(root, docks, { narrow: () => narrow, nextFrame: (fn) => frames.push(fn) });
  const [left, right] = side.element.children;
  /** The next frame comes. */
  const frame = () => { for (const fn of frames.splice(0)) fn(); };
  return { root, docks, side, left, right, frame };
}

test("each side has a button that says what it opens and whether it is open", () => {
  const { docks, left, right } = workbench();
  assert.equal(left.attrs["aria-expanded"], "false");
  assert.equal(left.attrs["aria-controls"], docks.left.id);
  assert.equal(right.attrs["aria-controls"], docks.right.id);
  assert.notEqual(docks.left.id, docks.right.id);
});

test("a button opens its drawer, moves the focus into it, and closes it again", () => {
  const { root, docks, left } = workbench();
  left.click();
  assert.ok(root.classList.contains("open-left"));
  assert.equal(left.attrs["aria-expanded"], "true");
  assert.equal(focused, docks.left);
  left.click();
  assert.ok(!root.classList.contains("open-left"));
  assert.equal(left.attrs["aria-expanded"], "false");
});

test("one drawer is open at a time", () => {
  const { root, left, right } = workbench();
  left.click();
  right.click();
  assert.ok(!root.classList.contains("open-left") && root.classList.contains("open-right"));
  assert.equal(left.attrs["aria-expanded"], "false");
  assert.equal(right.attrs["aria-expanded"], "true");
});

test("Escape closes the open drawer and gives the focus back to its button", () => {
  const { root, right, frame } = workbench();
  assert.equal(press("Escape"), false); // nothing open: the key is everyone else's
  right.click();
  assert.equal(press("a"), false);
  assert.equal(press("Escape"), true);
  frame();
  assert.ok(!root.classList.contains("open-right"));
  assert.equal(focused, right);
  assert.equal(press("Escape"), false);
});

test("Escape gives the focus back a frame before the button changes, so a screen reader says the change", () => {
  // In the same moment, NVDA reads the button as "expanded" and misses the change; a frame
  // apart, it reads the button, then says "collapsed", as when the button is pressed.
  const { root, right, frame } = workbench();
  right.click();
  press("Escape");
  assert.equal(focused, right);
  assert.equal(right.attrs["aria-expanded"], "true"); // not yet
  assert.ok(root.classList.contains("open-right"));
  frame();
  assert.equal(right.expandedWhenFocused, "true");
  assert.equal(right.attrs["aria-expanded"], "false");
  assert.ok(!root.classList.contains("open-right"));
  assert.equal(press("Escape"), false); // closed: the key is everyone else's again
});

test("with a dialog, a menu or the suggestions open over it, or help mode on, Escape is theirs and the drawer stays", () => {
  for (const what of ["body.help-mode", ".scrim", ".popover", ".menu", ".suggestions:not([hidden])"]) {
    const { root, right, frame } = workbench();
    right.click();
    inFront = what;
    assert.equal(press("Escape"), false, what);
    frame();
    assert.ok(root.classList.contains("open-right"), what);
    inFront = null;
    assert.equal(press("Escape"), true, "the next one is the drawer's");
  }
});

test("the View commands open the same drawers", () => {
  const { root, side } = workbench();
  side.toggle("left");
  assert.ok(root.classList.contains("open-left"));
});

test("in a wide window Escape is not taken, whatever was left open", () => {
  const { root, left } = workbench({ narrow: false });
  left.click();
  assert.equal(press("Escape"), false);
  assert.ok(root.classList.contains("open-left")); // inert there: the docks stand beside the results
});
