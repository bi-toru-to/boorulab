// A notice goes by itself, or with its ×: not from under the pointer, and leaving the
// keyboard where it was.
import { test } from "node:test";
import assert from "node:assert/strict";

class FakeNode {
  constructor(tag) {
    Object.assign(this, { tag, dataset: {}, attrs: {}, children: [], heard: {}, parent: null, hidden: false, text: "" });
    this.is = new Set(); // The states a selector asks for: ":hover", ":focus-visible".
    this.classList = { add: (name) => { this.name = name; }, toggle() {} };
    this.style = { setProperty() {}, removeProperty() {} };
  }
  setAttribute(name, value) { this.attrs[name] = value; }
  hasAttribute(name) { return name in this.attrs; }
  removeAttribute(name) { delete this.attrs[name]; }
  addEventListener(name, fn) { (this.heard[name] ||= []).push(fn); }
  append(...nodes) { for (const node of nodes) if (node instanceof FakeNode) { node.parent = this; this.children.push(node); } }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter((c) => c !== this); this.parent = null; }
  contains(el) { for (let e = el; e; e = e.parent) if (e === this) return true; return false; }
  get isConnected() { return body.contains(this); }
  get childElementCount() { return this.children.length; }
  get firstElementChild() { return this.children[0] ?? null; }
  matches(selector) {
    return selector.split(", ").some((s) => (s === ":focus-within" ? this.contains(document.activeElement) : this.is.has(s)));
  }
  focus() { document.activeElement = this; }
  fire(name, event = {}) { for (const fn of this.heard[name] || []) fn(event); }
}
const body = new FakeNode("body"), toasts = new FakeNode("div"), tooltip = new FakeNode("div"), field = new FakeNode("input");
body.append(toasts, tooltip, field);
globalThis.Node = FakeNode;
globalThis.document = {
  documentElement: { lang: "en" }, body, activeElement: field, addEventListener() {}, querySelectorAll: () => [],
  createElement: (tag) => new FakeNode(tag), createTextNode: (text) => Object.assign(new FakeNode("#text"), { text }),
  getElementById: (id) => ({ toasts, tooltip })[id],
};
globalThis.setInterval = () => 1;
globalThis.clearInterval = () => {};
let waits = [];
globalThis.setTimeout = (fn, ms) => waits.push({ fn, ms });
globalThis.clearTimeout = () => {};

const { showNotice } = await import("../../boorulab/gui/static/js/core/notices.js");
const { installTooltips } = await import("../../boorulab/gui/static/js/core/tooltip.js");
installTooltips({ settings: {} });

function notice(message = "Copied.", action = null) {
  for (const item of [...toasts.children]) item.remove();
  waits = []; document.activeElement = field; tooltip.hidden = true;
  const shown = showNotice(message, "ok", action);
  const item = toasts.children[toasts.children.length - 1];
  return { ...shown, item, x: item.children.find((c) => c.name === "toast-close"), act: item.children.find((c) => c.name === "toast-action") };
}
/** The keyboard comes to `el`, or the mouse presses it. */
const tabTo = (n, el) => { n.item.fire("focusin", { relatedTarget: document.activeElement }); el.is.add(":focus-visible"); el.focus(); };

test("the × closes a notice, and the keyboard stays in the box being typed in", () => {
  const n = notice();
  assert.equal(n.x.attrs["aria-label"], "Close");
  let kept = false;
  n.x.fire("mousedown", { preventDefault: () => { kept = true; } });
  assert.equal(kept, true);
  n.x.fire("click");
  assert.equal(toasts.children.length, 0);
  assert.equal(document.activeElement, field);
});

test("only the notice whose × it is goes", () => {
  const first = notice("One.");
  showNotice("Two.", "ok", null);
  first.x.fire("click");
  assert.equal(toasts.children.length, 1);
  assert.notEqual(toasts.children[0], first.item);
});

test("a notice waits while the pointer or the keyboard is on it", () => {
  const n = notice();
  n.item.is.add(":hover");
  assert.equal(waits[0].ms, 4000);
  waits[0].fn();
  assert.equal(toasts.children.length, 1, "a click meant for its × would be on what is below");
  n.item.is.delete(":hover");
  tabTo(n, n.x);
  waits[1].fn();
  assert.equal(toasts.children.length, 1);
  document.activeElement = field;
  waits[2].fn();
  assert.equal(toasts.children.length, 0);
});

test("closed by the keyboard, it gives the keyboard back; after its action's click, not", () => {
  let n = notice();
  tabTo(n, n.x);
  n.x.fire("click");
  assert.equal(document.activeElement, field);
  let ran = 0;
  n = notice("Deleted.", { label: "Undo", run: () => { ran += 1; assert.equal(toasts.children.length, 0); } });
  let kept = false;
  n.act.fire("mousedown", { preventDefault: () => { kept = true; } });
  assert.equal(kept, true, "a click on it takes the keyboard from nothing, as one on the ×");
  n.item.fire("focusin", { relatedTarget: field });
  n.act.focus(); // By the mouse, in a browser that moves the focus all the same, and does not show it.
  n.act.fire("click");
  assert.equal(ran, 1);
  assert.equal(document.activeElement, n.act, "the box is not opened again by a focus nobody gave it");
});

test("from one notice to the next, the keyboard still goes back to where it came from", () => {
  const first = notice("One.");
  showNotice("Two.", "ok", null);
  const second = { item: toasts.children[1], x: toasts.children[1].children.find((c) => c.name === "toast-close") };
  tabTo(first, first.x);
  tabTo(second, second.x);
  second.x.fire("click");
  assert.equal(document.activeElement, field);
});

test("a tooltip goes with the notice it is about, and no other does", () => {
  const n = notice();
  tooltip.hidden = false;
  n.close();
  assert.equal(tooltip.hidden, false);
  const m = notice();
  tooltip.hidden = false;
  m.x.setAttribute("aria-describedby", "tooltip");
  m.close();
  assert.equal(tooltip.hidden, true);
});

test("a notice says once that it's gone, by its ×, its button or its close()", () => {
  for (const by of ["x", "act", "close"]) {
    let gone = 0;
    const n = notice("Renamed.", { label: "Undo", run() {}, gone: () => { gone += 1; } });
    if (by === "close") n.close(); else n[by].fire("click");
    n.close();
    assert.equal(gone, 1, by);
  }
});
