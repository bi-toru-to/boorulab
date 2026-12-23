// A dialog resized by hand is pinned where it was, and from there it may take only the
// room left in the window: not the room it has when it is centred.
import { test } from "node:test";
import assert from "node:assert/strict";

const styles = () => {
  const style = {};
  for (const [name, fn] of Object.entries({
    setProperty(key, value) { style[key] = value; },
    removeProperty(key) { delete style[key]; },
  })) Object.defineProperty(style, name, { value: fn });
  return style;
};
class FakeElement {
  constructor(tag) {
    Object.assign(this, { tag, dataset: {}, attrs: {}, children: [], listeners: {}, style: styles() });
    const names = new Set();
    this.classList = { add: (n) => names.add(n), remove: (n) => names.delete(n), contains: (n) => names.has(n) };
  }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  append(...children) { this.children.push(...children); }
  querySelector() { return null; }
  focus() {}
  remove() {}
  fire(name, event) { for (const fn of [...this.listeners[name] || []]) fn({ button: 0, preventDefault() {}, ...event }); }
}
const page = new FakeElement("window");
page.removeEventListener = (name, fn) => { page.listeners[name] = (page.listeners[name] || []).filter((f) => f !== fn); };
Object.assign(globalThis, {
  Node: FakeElement, window: page, innerWidth: 1280, innerHeight: 800,
  document: {
    documentElement: { lang: "en" }, body: new FakeElement("body"), activeElement: null,
    createElement: (tag) => new FakeElement(tag), createTextNode: (text) => text,
    addEventListener() {}, removeEventListener() {}, getElementById: () => null,
  },
});

const { openDialog } = await import("../../boorulab/gui/static/js/core/dialog.js");

let opened = 0;
/** A dialog that is on screen at `rect`, and how to drag its grips. Each has a title of its
 * own, as the size one is left at is kept under it. */
function dialogAt(rect, spec) {
  const { box } = openDialog({ title: `dialog ${opened++}`, body: new FakeElement("p"), ...spec });
  box.getBoundingClientRect = () => rect;
  const grip = (edge) => box.children.find((el) => el.classList?.contains(`grip-${edge}`));
  const drag = (edge, dx, dy) => {
    grip(edge).fire("pointerdown", { clientX: 0, clientY: 0 });
    page.fire("pointermove", { clientX: dx, clientY: dy });
    page.fire("pointerup", {});
  };
  return { style: box.style, drag };
}
const SETTINGS = { left: 210, top: 176, width: 860, height: 448 };
const ABOUT = { left: 430, top: 255, width: 420, height: 290 };

test("dragged by its right edge, it may grow only as far down as the window goes", () => {
  const { style, drag } = dialogAt(SETTINGS, { width: 860 });
  assert.equal(style["max-height"], "calc(100vh - 16px)", "centred, it has the whole window");
  drag("e", -445, 0);
  assert.equal(style.width, "415px");
  assert.equal(style.height, undefined, "its height is still its content's");
  assert.equal(style["max-height"], "calc(100vh - 184px)");
});

test("dragged by its bottom edge, one that was given no width keeps the width it has", () => {
  const { style, drag } = dialogAt(ABOUT, { size: "s" });
  assert.equal(style.width, undefined);
  drag("s", 0, 64);
  assert.equal(style.width, "420px");
  assert.equal(style.height, "354px");
  assert.equal(style["max-width"], "calc(100vw - 438px)");
});

test("dragged past the window, it stops short of it", () => {
  const { style, drag } = dialogAt(SETTINGS, { width: 860 });
  drag("se", 5000, 5000);
  assert.equal(style.width, "1062px"); // 1280 less 210 and the margin
  assert.equal(style.height, "616px"); // 800 less 176 and the margin
});

test("a window that changes size centres it again, with the whole window's room", () => {
  const { style, drag } = dialogAt(ABOUT, { size: "s" });
  page.fire("resize", {});
  assert.equal(style["max-width"], undefined, "one never dragged keeps its own widest");
  drag("s", 0, 64);
  page.fire("resize", {});
  assert.equal(style.position, undefined);
  assert.equal(style.top, undefined);
  assert.equal(style.width, "420px");
  assert.equal(style["max-height"], "calc(100vh - 16px)");
});
