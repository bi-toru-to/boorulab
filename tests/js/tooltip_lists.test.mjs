// A tooltip stands under its control, where a list of choices opens too: while the control's own
// list is open (the search's suggestions, a dropdown's choices) it shows none. A row of a list has
// its tooltip beside the list, as under the row it would hide the rows that come next.
import { test } from "node:test";
import assert from "node:assert/strict";

const heard = {};
const placed = {};
const tooltip = { hidden: true, classList: { toggle() {} }, style: { setProperty(name, value) { placed[name] = value; } },
  getBoundingClientRect: () => ({ width: 100, height: 20 }) };
let due = null; // what the tooltip's delay ends with
const onPage = {}; // what the page has of a class: the open menus
Object.assign(globalThis, {
  innerWidth: 1280, innerHeight: 800,
  CSS: { supports: (what) => what === "selector(:open)" },
  setTimeout: (fn) => { due = fn; return 1; }, clearTimeout: () => { due = null; },
  document: { documentElement: { lang: "en" }, body: { classList: { toggle() {} } }, getElementById: () => tooltip,
    querySelectorAll: (what) => onPage[what],
    addEventListener: (type, fn) => { (heard[type] ||= []).push(fn); } },
});
/** A control with a tooltip; `open` is whether its list is, and `inner` a control inside it. */
globalThis.Element = class {
  constructor(what, { open = false, inner = null } = {}) { Object.assign(this, { what, open, inner, dataset: { tip: "What it does" }, isConnected: true }); }
  closest(selector) { return selector.startsWith("[data-tip]") ? this : null; }
  contains() { return false; }
  setAttribute() {}
  removeAttribute() {}
  getBoundingClientRect() { return { left: 0, top: 0, bottom: 20, width: 100 }; }
  matches(selector) { return this.open && selector.split(", ").includes(this.what); }
  querySelector(selector) { return this.inner?.matches(selector) ? this.inner : null; }
};
const SEARCH = "[role=combobox][aria-expanded=true]";
const DROPDOWN = "select:open";

const { installTooltips, hideTooltip, besideList } = await import("../../boorulab/gui/static/js/core/tooltip.js");
const app = { tip: () => null, settings: {}, emit() {} };
installTooltips(app);

/** Whether the tooltip shows once the pointer has rested on `el`. */
function restOn(el) {
  for (const fn of heard.pointerdown) fn(); // a press takes the last one away
  for (const fn of heard.pointerover) fn({ target: el });
  due?.();
  return !tooltip.hidden;
}

test("a control shows its tooltip, but not over its own open list", () => {
  for (const what of [SEARCH, DROPDOWN]) {
    assert.equal(restOn(new Element(what)), true, `${what}, its list closed`);
    assert.equal(restOn(new Element(what, { open: true })), false, what);
    assert.equal(restOn(new Element("label", { inner: new Element(what, { open: true }) })), false, `around ${what}`);
  }
});

test("a choice in an open list has its own tooltip", () => {
  assert.equal(restOn(new Element("option")), true);
});

const rect = (left, top, right, bottom) => ({ left, top, right, bottom, width: right - left, height: bottom - top });
const WINDOW = { width: 1280, height: 800 };
const TIP = { width: 100, height: 20 };

test("a row's tooltip stands level with it beside the list: right, left, below or above, where there is room", () => {
  const at = (list, tip = TIP, room = WINDOW) => besideList(rect(list.left + 5, 300, list.right - 5, 320), list, tip, room);
  assert.deepEqual(at(rect(200, 250, 400, 450)), { left: 408, top: 300 }, "to the right");
  assert.deepEqual(at(rect(1000, 250, 1200, 450)), { left: 892, top: 300 }, "to the left");
  assert.deepEqual(at(rect(20, 250, 1260, 450)), { left: 590, top: 458 }, "below");
  assert.deepEqual(at(rect(20, 250, 1260, 790)), { left: 590, top: 222 }, "above");
  assert.deepEqual(at(rect(20, 5, 1260, 795)), { left: 590, top: 272 }, "with no room around the list, over the rows before its own");
  assert.deepEqual(besideList(rect(25, 6, 1255, 26), rect(20, 5, 1260, 795), TIP, WINDOW), { left: 590, top: 34 }, "the first row has none before it");
});

test("a row at the window's edge keeps its tooltip inside the window", () => {
  const tall = { width: 100, height: 60 };
  assert.equal(besideList(rect(200, 5, 400, 25), rect(200, 5, 400, 795), tall, WINDOW).top, 4);
  assert.equal(besideList(rect(200, 770, 400, 790), rect(200, 5, 400, 795), tall, WINDOW).top, 736);
  assert.equal(besideList(rect(2, 300, 100, 320), rect(2, 250, 1276, 450), TIP, WINDOW).left, 4);
});

test("in the narrowest window a tooltip as wide as app.css lets it be still has a place off the rows to come", () => {
  const narrow = { width: 320, height: 700 };
  const row = rect(21, 284, 299, 308);
  const filters = rect(8, 8, 312, 692); // "+ Filter" there: no room around it
  assert.deepEqual(besideList(row, filters, { width: 312, height: 42 }, narrow), { left: 4, top: 234 }, "the window less 4 pixels a side");
  assert.deepEqual(besideList(row, filters, { width: 316, height: 42 }, narrow), { left: 4, top: 316 }, "any wider has none, and is under its row");
});

test("a zoomed window, a fraction wider than the whole pixels it says, has the same places", () => {
  // 500 pixels at 150%: 333.33 wide, and app.css lets a tooltip be 8 less than that.
  const zoomed = { width: 333, height: 700 };
  const filters = rect(8, 8, 325.33, 692);
  assert.deepEqual(besideList(rect(21, 284, 312, 308), filters, { width: 325.33, height: 42 }, zoomed), { left: 4, top: 234 });
});

test("what a row's tooltip keeps clear of: its dropdown, every open menu, the suggestions and their box, the filters' window", () => {
  const part = (what, box, more = {}) => ({ matches: (selector) => selector === what, closest: () => null, getBoundingClientRect: () => box, ...more });
  const row = (list) => Object.assign(new Element("row"), { getBoundingClientRect: () => rect(210, 300, 290, 320),
    closest: (selector) => (selector.startsWith("option,") ? list : null) });
  const after = (list) => { const el = row(list); const target = el.closest; el.closest = (s) => (s.startsWith("[data-tip]") ? el : target(s)); assert.equal(restOn(el), true); return placed.left; };
  const select = { options: [part("option", rect(205, 300, 350, 320)), part("option", rect(0, 0, 0, 0))], getBoundingClientRect: () => rect(200, 270, 300, 295) };
  assert.equal(after(part("option", null, { closest: (selector) => (selector === "select" ? select : null) })), "358px", "a choice wider than its box; one not shown counts for nothing");
  onPage[".menu"] = [part(".menu", rect(200, 50, 400, 500)), part(".menu", rect(400, 250, 600, 450))];
  assert.equal(after(onPage[".menu"][0]), "608px", "the menu's submenu too");
  const box = part(".search-box", rect(200, 250, 640, 280));
  assert.equal(after(part(".suggestions", rect(200, 284, 500, 480), { parentElement: box })), "648px");
  const popover = part(".popover", rect(200, 50, 520, 700));
  assert.equal(after(part(".menu-list", rect(210, 90, 500, 2000), { closest: (selector) => (selector === ".popover" ? popover : null) })), "528px");
});

test("a list that opens takes away the tooltip that was there, or on its way", () => {
  assert.equal(restOn(new Element(SEARCH)), true);
  hideTooltip();
  assert.equal(tooltip.hidden, true);
  for (const fn of heard.pointerover) fn({ target: new Element(SEARCH) });
  hideTooltip();
  assert.equal(due, null);
});

test("an Escape that closed a list in front leaves help mode on, and the next leaves it", () => {
  app.helpMode = true;
  const press = (defaultPrevented) => {
    const event = { key: "Escape", defaultPrevented, preventDefault() { this.defaultPrevented = true; } };
    for (const fn of heard.keydown) fn(event);
    return event;
  };
  press(true); // the search box closed its suggestions with it
  assert.equal(app.helpMode, true);
  const event = press(false);
  assert.equal(app.helpMode, false);
  assert.equal(event.defaultPrevented, true, "and it is no shortcut's as well");
});

test("help mode explains a control whatever is open", () => {
  app.helpMode = true;
  const el = new Element(DROPDOWN, { open: true });
  el.closest = (what) => (what.startsWith("[data-tip]") ? el : null);
  for (const fn of heard.click) fn({ type: "click", target: el, preventDefault() {}, stopImmediatePropagation() {} });
  assert.equal(tooltip.hidden, false);
  app.helpMode = false;
});
