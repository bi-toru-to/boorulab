// h(): a false prop leaves a switch out, but turns off an attribute that is on by default.
import { test } from "node:test";
import assert from "node:assert/strict";

class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.attrs = {};
    this.spellcheck = true;
    this.disabled = false;
    this.classList = { add: () => {} };
  }
  setAttribute(name, value) { this.attrs[name] = value; }
  append() {}
}
globalThis.Node = FakeElement;
globalThis.document = {
  querySelector: () => null,
  documentElement: { lang: "en" },
  createElement: (tag) => new FakeElement(tag),
  createTextNode: (text) => text,
};

const { h } = await import("../../boorulab/gui/static/js/core/dom.js");

test("spellcheck: false turns the browser's spellcheck off", () => {
  assert.equal(h("textarea", { spellcheck: false }).spellcheck, false);
});

test("a false switch is left out", () => {
  const el = h("button", { disabled: false, hidden: false });
  assert.equal(el.disabled, false);
  assert.deepEqual(el.attrs, {});
});
