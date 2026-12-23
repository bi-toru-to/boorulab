// Pop-ups keep to the window and to themselves: a submenu opens where there is room for it,
// and in passing only where it hides nothing; the arrow keys stay in it, and a key pressed in
// an open dropdown, or a press beside it, reaches nothing else.
import { test } from "node:test";
import assert from "node:assert/strict";

const listeners = [];
let pageDraws = true;
Object.assign(globalThis, {
  window: { addEventListener: (type, fn, capture) => listeners.push({ type, fn, capture }) },
  CSS: { supports: (name, value) => pageDraws && name === "appearance" && value === "base-select" },
});
const { submenuPlace, installDropdowns, menuBar } = await import("../../boorulab/gui/static/js/core/menu.js");

const rect = (left, top, width, height) => ({ left, top, right: left + width, bottom: top + height, width, height });
const sub = { width: 220, height: 200 };
const inside = (at, size, room) => at.left >= 0 && at.left + size.width <= room.width
  && at.top >= 0 && at.top + Math.min(size.height, at.height) <= room.height;

test("a submenu opens beside its entry: on the right, or the left where the right is short", () => {
  const room = { width: 1280, height: 800 };
  const right = submenuPlace(rect(105, 100, 210, 24), rect(100, 30, 220, 300), sub, room);
  assert.deepEqual([right.left, right.top], [316, 100]);
  const left = submenuPlace(rect(1005, 100, 210, 24), rect(1000, 30, 220, 300), sub, room);
  assert.deepEqual([left.left, left.top], [784, 100]);
  assert.deepEqual([right.covers, left.covers], [false, false]);
});

test("in a window too narrow for both, it opens under its entry, inside the window", () => {
  for (const width of [320, 375, 420]) {
    const room = { width, height: 700 };
    for (const menuLeft of [4, 60, width - 224]) {
      const entry = rect(menuLeft + 5, 200, 210, 24);
      const at = submenuPlace(entry, rect(menuLeft, 30, 220, 300), sub, room);
      assert.ok(inside(at, sub, room), `${width} wide, menu at ${menuLeft}: ${JSON.stringify(at)}`);
      assert.equal(at.top, entry.bottom, "under the entry, not over it");
      assert.equal(at.covers, true, "over the menu's entries below");
    }
  }
});

test("near the bottom it opens over its entry, and never covers it", () => {
  const room = { width: 375, height: 500 };
  const entry = rect(65, 400, 210, 24);
  const at = submenuPlace(entry, rect(60, 30, 220, 420), sub, room);
  assert.ok(inside(at, sub, room));
  assert.equal(at.top + sub.height, entry.top);
  // Too tall for either side: the larger side's room, and it scrolls.
  const low = submenuPlace(rect(65, 140, 210, 24), rect(60, 30, 220, 200), { width: 220, height: 400 }, { width: 375, height: 320 });
  assert.deepEqual([low.top, low.height], [164, 152]);
});

test("a submenu taller than the room beside its entry moves up", () => {
  const room = { width: 640, height: 320 };
  const at = submenuPlace(rect(105, 100, 210, 24), rect(100, 30, 220, 270), { width: 220, height: 298 }, room);
  assert.ok(inside(at, { width: 220, height: 298 }, room));
});

test("a key pressed in an open dropdown goes no further, and any other does", () => {
  installDropdowns();
  const { type, fn, capture } = listeners.find((l) => l.type === "keydown");
  assert.deepEqual([type, capture], ["keydown", true], "before every other listener of the page");
  const stopped = (select) => {
    let stop = false;
    fn({ key: "Escape", target: { closest: () => select }, stopPropagation() { stop = true; } });
    return stop;
  };
  assert.equal(stopped({ matches: (s) => s === ":open" }), true);
  assert.equal(stopped({ matches: () => false }), false, "a closed dropdown: Escape closes its dialog");
  assert.equal(stopped(null), false, "no dropdown");
  fn({ key: "Escape", target: globalThis.window, stopPropagation() { assert.fail("not from the window itself"); } });
});

test("a press beside an open dropdown closes its list and no more; any other press goes on", () => {
  const { fn, capture } = listeners.find((l) => l.type === "pointerdown");
  assert.equal(capture, true, "before every other listener of the page");
  const option = {};
  const stopped = (open, target) => {
    globalThis.document = { querySelector: (what) => (what === "select:open" && open ? { contains: (el) => el === option } : null) };
    let stop = false;
    fn({ target, stopPropagation() { stop = true; } });
    return stop;
  };
  assert.equal(stopped(true, {}), true, "the darkened area: its dialog stays open");
  assert.equal(stopped(true, option), false, "a choice in the list itself");
  assert.equal(stopped(false, {}), false, "no list open: the darkened area closes the dialog");
});

test("where the browser draws its own list, its keys need no keeping", () => {
  pageDraws = false;
  const before = listeners.length;
  installDropdowns();
  assert.equal(listeners.length, before);
});

// A page of just a menu bar with one menu: "Panels" and "Theme" have a submenu, "Zoom" none.
// Menus are 220 pixels wide, at the left edge, and each entry is 24 high.
class FakeElement {
  constructor(tag) {
    Object.assign(this, { tag, children: [], listeners: {}, dataset: {}, attrs: {}, textContent: "" });
    this.style = { setProperty() {} };
    const names = new Set();
    this.classList = { add: (n) => names.add(n), remove: (n) => names.delete(n), contains: (n) => names.has(n) };
  }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  append(...children) { for (const c of children) { c.parent = this; this.children.push(c); } }
  remove() { this.parent.children = this.parent.children.filter((c) => c !== this); }
  contains(el) { return el === this || this.children.some((c) => c.contains?.(el)); }
  querySelector(what) {
    assert.equal(what, "button:not(:disabled)", "the only one asked for");
    return this.querySelectorAll()[0] ?? null;
  }
  querySelectorAll() { return this.children.filter((c) => c.classList?.contains("menu-entry") && !("disabled" in c.attrs)); }
  focus() { document.activeElement = this; }
  get childElementCount() { return this.children.length; }
  get firstChild() { return this.children[0] ?? null; }
  getBoundingClientRect() { return this.classList.contains("menu") ? rect(4, 30, 220, 200) : rect(9, 60, 210, 24); }
  fire(name, detail = 1) { for (const fn of this.listeners[name] || []) fn({ detail, preventDefault() {} }); }
}

/** The menu opened in a window `innerWidth` wide; `shown()` names the submenus on screen. */
function menuIn(innerWidth) {
  const body = new FakeElement("body");
  let onKey = null;
  Object.assign(globalThis, {
    Node: FakeElement, innerWidth, innerHeight: 800,
    document: { body, documentElement: { lang: "en" }, activeElement: null, createElement: (tag) => new FakeElement(tag),
      createTextNode: (text) => ({ text }), removeEventListener() {},
      addEventListener(name, fn) { if (name === "keydown") onKey = fn; } },
  });
  window.removeEventListener = () => {};
  const items = [{ id: "panels", label: "Panels", items: () => [{ label: "Jobs", run() {} }] },
    { id: "zoom", label: "Zoom", run() {} },
    { id: "theme", label: "Theme", items: () => ["Dark", "Old", "Light"].map((x) => ({ label: x, enabled: x !== "Old", run() {} })) },
    { id: "sort", label: "Sort", items: () => ["Off", "Newest", "Oldest"].map((x) => ({ label: x, enabled: x !== "Off", run() {} })) }];
  const bar = menuBar({
    sorted: (kind) => (kind === "menus" ? [{ id: "view", label: "View" }] : items.map((x) => ({ menu: "view", ...x }))),
    commands: () => [], keymap: () => ({ byCommand: new Map() }), on() {},
  });
  bar.children[0].fire("click");
  const menu = body.children.at(-1);
  const label = (el) => el.children[1].children[0].text;
  const entry = (name) => menu.children.find((c) => !c.classList.contains("menu") && label(c) === name);
  const press = (key) => {
    const event = { key, preventDefault() {}, stopPropagation() {} };
    const at = document.activeElement;
    onKey(event); // the page hears it before the entry does
    for (const fn of at?.listeners.keydown || []) fn(event);
    if (key === "Enter") at.fire("click", 0); // as a browser does, with no pointer's count
    return document.activeElement && label(document.activeElement);
  };
  return { press, enter: (name) => entry(name).fire("pointerenter"), click: (name) => entry(name).fire("click"),
    shown: () => menu.children.filter((c) => c.classList.contains("sub")).map((s) => label(s.children[0])) };
}

test("a submenu with room beside its menu opens in passing, and a click keeps it open", () => {
  const m = menuIn(1280);
  m.enter("Panels");
  assert.deepEqual(m.shown(), ["Jobs"]);
  m.enter("Theme");
  assert.deepEqual(m.shown(), ["Dark"]);
  m.click("Theme");
  assert.deepEqual(m.shown(), ["Dark"]);
  m.enter("Zoom");
  assert.deepEqual(m.shown(), []);
});

test("one that would cover the menu opens on a click only, so the entries below stay in reach", () => {
  const m = menuIn(375);
  m.enter("Panels");
  assert.deepEqual(m.shown(), [], "passing over Panels on the way to Theme hides nothing");
  m.click("Panels");
  assert.deepEqual(m.shown(), ["Jobs"]);
  m.enter("Panels");
  assert.deepEqual(m.shown(), ["Jobs"], "back from the submenu to its entry: it stays");
  m.click("Panels");
  assert.deepEqual(m.shown(), [], "the next click closes it");
  m.click("Panels");
  m.enter("Theme");
  assert.deepEqual(m.shown(), [], "another entry closes it, and waits for its own click");
  m.click("Theme");
  assert.deepEqual(m.shown(), ["Dark"]);
});

for (const width of [1280, 375]) {
  test(`the arrow keys go through a submenu, and back to its entry (${width} wide)`, () => {
    const m = menuIn(width);
    const press = (...keys) => keys.map((key) => m.press(`Arrow${key}`));
    assert.deepEqual(press("Down", "Down", "Down"), ["Panels", "Zoom", "Theme"]);
    assert.deepEqual(press("Right", "Down", "Down", "Up"), ["Dark", "Light", "Dark", "Light"], "round it, past one that's off");
    assert.deepEqual(m.shown(), ["Dark"], "open all along");
    assert.deepEqual(press("Left"), ["Theme"]);
    assert.deepEqual(m.shown(), []);
    assert.deepEqual(press("Up", "Left"), ["Zoom", "Zoom"], "on from there; left does nothing in the menu itself");
  });

  test(`a submenu opened by Enter takes the focus, so the arrows go on in it (${width} wide)`, () => {
    const m = menuIn(width);
    for (let i = 0; i < 3; i++) m.press("ArrowDown");
    assert.equal(m.press("Enter"), "Dark");
    assert.equal(m.press("ArrowDown"), "Light");
    assert.deepEqual(m.shown(), ["Dark"], "open all along");
    assert.equal(m.press("ArrowLeft"), "Theme");
    m.press("ArrowDown");
    assert.equal(m.press("Enter"), "Newest", "past a first choice that's off");
    assert.equal(m.press("ArrowLeft"), "Sort");
    assert.equal(m.press("ArrowRight"), "Newest", "and so by the right arrow");
  });
}

test("in a menu the pointer opened, down goes to the first entry and up to the last", () => {
  assert.equal(menuIn(1280).press("ArrowDown"), "Panels");
  assert.equal(menuIn(1280).press("ArrowUp"), "Sort");
});

test("going on in the menu by keys closes a submenu the pointer opened", () => {
  const m = menuIn(1280);
  m.press("ArrowDown");
  m.enter("Panels");
  assert.deepEqual(m.shown(), ["Jobs"]);
  assert.equal(m.press("ArrowDown"), "Zoom");
  assert.deepEqual(m.shown(), []);
});
