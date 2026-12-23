// A tag in the Inspector is one Tab stop: the tag itself. Its + and − are reached from
// it with the arrow keys, so a post with many tags is not three stops a tag.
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
    this.classList = { add() {}, toggle() {}, contains: () => false };
  }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  append(child) { this.children.push(child); }
  focus() { focused = this; }
  /** Every button under this element, in order. */
  querySelectorAll() {
    const found = [];
    const walk = (el) => { for (const c of el.children || []) { if (c.tag === "button") found.push(c); walk(c); } };
    walk(this);
    return found;
  }
}
globalThis.Node = FakeElement;
globalThis.document = {
  querySelector: () => null,
  documentElement: { lang: "en" },
  createElement: (tag) => new FakeElement(tag),
  createTextNode: (text) => text,
  addEventListener() {},
};

const { tagButton } = await import("../../boorulab/gui/static/js/workbench/panels.js");

function row() {
  const added = [];
  const el = tagButton({ qc: { addTerm: (term) => added.push(term) } }, "forest", "general");
  const [tag, plus, minus] = el.querySelectorAll("button");
  const press = (key, on) => {
    const event = { key, target: on, currentTarget: el, prevented: false, preventDefault() { this.prevented = true; } };
    for (const fn of el.listeners.keydown || []) fn(event);
    return event;
  };
  return { el, tag, plus, minus, press, added };
}

test("only the tag itself is a Tab stop", () => {
  const { tag, plus, minus } = row();
  assert.equal(tag.attrs.tabindex, undefined); // a button's own
  assert.equal(plus.attrs.tabindex, "-1");
  assert.equal(minus.attrs.tabindex, "-1");
  assert.equal(plus.attrs["aria-label"], "Require forest");
  assert.equal(minus.attrs["aria-label"], "Exclude forest");
});

test("the arrow keys reach + and − from the tag, and come back", () => {
  const { tag, plus, minus, press } = row();
  assert.ok(press("ArrowRight", tag).prevented);
  assert.equal(focused, plus);
  press("ArrowRight", plus);
  assert.equal(focused, minus);
  assert.equal(press("ArrowRight", minus).prevented, false); // the last: the key is the page's
  press("ArrowLeft", minus);
  press("ArrowLeft", plus);
  assert.equal(focused, tag);
  assert.equal(press("ArrowLeft", tag).prevented, false);
  assert.equal(press("a", tag).prevented, false);
});
