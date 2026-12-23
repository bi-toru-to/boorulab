// A form made from a schema keeps every change made in it, redrawn or not: the second
// field changed must not put the first back to what the form opened with.
import { test } from "node:test";
import assert from "node:assert/strict";

class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.attrs = {};
    this.children = [];
    this.listeners = {};
    this.classList = { add: () => {} };
    this.value = "";
    this.checked = false;
  }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  append(child) { this.children.push(child); }
  /** What the browser does when the person changes the control. */
  change(set) {
    Object.assign(this, set);
    for (const fn of this.listeners.change || []) fn();
  }
  /** Every control under this element, in order. */
  controls() {
    return this.children.flatMap((c) => (c instanceof FakeElement
      ? (["input", "select"].includes(c.tag) ? [c] : c.controls()) : []));
  }
}
globalThis.Node = FakeElement;
globalThis.document = {
  querySelector: () => null,
  documentElement: { lang: "en" },
  createElement: (tag) => new FakeElement(tag),
  createTextNode: (text) => text,
};

const { schemaForm } = await import("../../boorulab/gui/static/js/core/form.js");

const SCHEMA = { properties: {
  underscores: { type: "boolean", default: false },
  prefix: { type: "string", default: "" },
  limit: { type: "integer", default: 0 },
} };

test("a second change keeps the first, with no redraw between them", () => {
  const seen = [];
  const form = schemaForm(SCHEMA, { underscores: false, prefix: "", limit: 0 }, (next) => seen.push(next));
  const [underscores, prefix, limit] = form.controls();
  underscores.change({ checked: true });
  prefix.change({ value: "by " });
  limit.change({ value: "3" });
  assert.deepEqual(seen, [
    { underscores: true, prefix: "", limit: 0 },
    { underscores: true, prefix: "by ", limit: 0 },
    { underscores: true, prefix: "by ", limit: 3 },
  ]);
});

test("the values the form opened with are left as they were", () => {
  const opened = { underscores: false, prefix: "" };
  const form = schemaForm(SCHEMA, opened, () => {});
  form.controls()[0].change({ checked: true });
  assert.deepEqual(opened, { underscores: false, prefix: "" });
});
