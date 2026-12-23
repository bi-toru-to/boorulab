// The search box's suggestions: typed fast and searched at once with Enter, the word's
// suggestions, still on their way, must not open over the results.
import { test } from "node:test";
import assert from "node:assert/strict";

class FakeElement {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.attrs = {};
    this.children = [];
    this.listeners = {};
    this.dataset = {};
    this.style = { setProperty: () => {}, removeProperty: () => {} };
    this.classList = { add: () => {}, remove: () => {}, toggle: () => {} };
    this.hidden = false;
    this.value = "";
    this.scrollHeight = 20;
    this.offsetWidth = 300;
  }
  getBoundingClientRect() { return { width: this.offsetWidth }; }
  get selectionEnd() { return this.value.length; }
  setSelectionRange() {}
  setAttribute(name, value) { this.attrs[name] = String(value); }
  getAttribute(name) { return this.attrs[name] ?? null; }
  removeAttribute(name) { delete this.attrs[name]; }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  removeEventListener() {}
  dispatch(name, event = {}) {
    for (const fn of this.listeners[name] || []) fn({ preventDefault() {}, stopPropagation() {}, ...event });
  }
  append(child) { this.children.push(child); }
  replaceChildren(...children) { this.children = children; }
  get firstChild() { return this.children[0] ?? null; }
  removeChild(child) { this.children = this.children.filter((c) => c !== child); }
  querySelectorAll() { return []; }
  contains(el) { return el === this || this.children.some((c) => c instanceof FakeElement && c.contains(el)); }
  focus() { globalThis.document.activeElement = this; }
}
globalThis.Node = FakeElement;
globalThis.ResizeObserver = class { observe() {} disconnect() {} };
globalThis.getComputedStyle = () => ({ lineHeight: "20px", paddingTop: "0px" });
globalThis.document = {
  activeElement: null,
  documentElement: { lang: "en" },
  querySelector: () => null,
  createElement: (tag) => new FakeElement(tag),
  createTextNode: (text) => text,
  addEventListener: () => {},
  removeEventListener: () => {},
};

const { searchBar } = await import("../../boorulab/gui/static/js/workbench/search.js");
const { installTooltips } = await import("../../boorulab/gui/static/js/core/tooltip.js");

const wait = (ms) => new Promise((done) => setTimeout(done, ms));

/** A search box whose server answers suggestions after `delay` ms. */
function box(delay) {
  const searched = [];
  const app = {
    settings: {},
    catalog: null,
    keysFor: () => [],
    sorted: () => [],
    saveSettings: () => Promise.resolve(),
    store: { get: (key) => (key === "db" ? "e621" : undefined), on: () => () => {}, state: { text: "" } },
    qc: { setText: (text, how) => { if (how?.now) searched.push(text); } },
    api: {
      op: async (name) => {
        assert.equal(name, "suggest");
        await wait(delay);
        return [{ name: "forest", count: 10 }];
      },
    },
  };
  const bar = searchBar(app, []);
  const find = (el, tag) => el.tagName === tag ? el
    : el.children?.reduce((got, c) => got || (c instanceof FakeElement ? find(c, tag) : null), null);
  const input = find(bar, "TEXTAREA");
  const list = find(bar, "UL");
  input.focus();
  const type = (text) => { input.value = text; input.dispatch("input"); };
  const enter = () => input.dispatch("keydown", { key: "Enter", shiftKey: false });
  return { input, list, searched, type, enter };
}

test("typed slowly, the word's suggestions open", async () => {
  const b = box(10);
  b.type("fores");
  await wait(300);
  assert.equal(b.list.hidden, false);
  assert.equal(b.input.getAttribute("aria-expanded"), "true");
});

test("the suggestions take away the box's tooltip, which stands where they open", async () => {
  const tooltip = { hidden: true };
  document.getElementById = () => tooltip;
  installTooltips({ settings: {} });
  const b = box(10);
  tooltip.hidden = false;
  b.type("fores");
  assert.equal(tooltip.hidden, false, "not before");
  await wait(300);
  assert.equal(b.list.hidden, false);
  assert.equal(tooltip.hidden, true);
});

test("Enter before the suggestions were asked for: none open after the search", async () => {
  const b = box(10);
  b.type("fores");
  b.enter(); // within the box's pause before it asks
  await wait(300);
  assert.deepEqual(b.searched, ["fores"]);
  assert.equal(b.list.hidden, true);
});

test("Enter while the suggestions are on their way: they are dropped", async () => {
  const b = box(200);
  b.type("fores");
  await wait(180); // asked, not yet answered
  b.enter();
  await wait(300);
  assert.deepEqual(b.searched, ["fores"]);
  assert.equal(b.list.hidden, true);
});

test("after Enter, typing on asks again", async () => {
  const b = box(10);
  b.type("fores");
  b.enter();
  b.type("forest riv");
  await wait(300);
  assert.equal(b.list.hidden, false);
});

test("the box counts its text's lines with no scrollbar, at its own width", () => {
  const { input } = box(10);
  const style = {};
  input.style = { setProperty(name, value) { style[name] = value; }, removeProperty(name) { delete style[name]; } };
  // Lines of 17.55 pixels between paddings of 3.2. A scrollbar, or the narrower box that
  // hiding one gives, takes the last word to one line more; a taller box hides a short text.
  let text = 2;
  const lines = () => text + (style["overflow-y"] === "hidden" && style.width === "300px" && style.flex === "none" ? 0 : 1);
  Object.defineProperty(input, "scrollHeight", {
    get: () => Math.round(Math.max(lines() * 17.55 + 6.4, style.height === "0" && style["min-height"] === "0" ? 0 : 62)),
  });
  globalThis.getComputedStyle = () => ({ lineHeight: "17.55px", paddingTop: "3.225px" });
  const type = (count) => { text = count; input.dispatch("input"); return { ...style }; };
  assert.deepEqual(type(2), { "--lines": "2" }, "and nothing of the counting stays");
  assert.deepEqual(type(7), { "--lines": "7" });
  assert.deepEqual(type(1), { "--lines": "1" }, "shorter again");
  globalThis.getComputedStyle = () => ({ lineHeight: "", paddingTop: "" });
  assert.deepEqual(type(1), { "--lines": "1" }, "not on the page yet");
});
