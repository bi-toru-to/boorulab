// One Escape closes one thing, the one in front: what is open in a dialog, a list of
// suggestions or a term's editor, before the dialog, and a dialog before the one under it.
import { test } from "node:test";
import assert from "node:assert/strict";

/** Elements in a tree, and a page whose events go down it and up again, as a browser's do:
 * who hears a key first is what these tests are about. */
class FakeNode {
  constructor(tag) {
    Object.assign(this, { tag, dataset: {}, attrs: {}, children: [], heard: [], parent: null, hidden: false });
    this.style = { setProperty() {}, removeProperty() {} };
    this.classList = { add() {}, remove() {}, toggle() {}, contains: () => false };
  }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(name, fn, capture = false) { this.heard.push({ name, fn, capture: !!capture }); }
  removeEventListener(name, fn, capture = false) {
    this.heard = this.heard.filter((x) => x.name !== name || x.fn !== fn || x.capture !== !!capture);
  }
  append(...children) { for (const child of children) { this.children.push(child); if (child instanceof FakeNode) child.parent = this; } }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter((c) => c !== this); this.parent = null; }
  before(node) {
    node.remove();
    const { parent } = this;
    parent.children.splice(parent.children.indexOf(this), 0, node);
    node.parent = parent;
  }
  /** Whether `other` comes after this in the page (4) or before it (2), as a browser says. */
  compareDocumentPosition(other) {
    const order = [];
    const walk = (node) => { order.push(node); for (const c of node.children) if (c instanceof FakeNode) walk(c); };
    walk(page);
    return order.indexOf(other) > order.indexOf(this) ? 4 : 2;
  }
  contains(el) { for (let e = el; e; e = e.parent) if (e === this) return true; return false; }
  get isConnected() { return document.contains(this); }
  getBoundingClientRect() { return { left: 0, top: 0, right: 10, bottom: 10, width: 10, height: 10 }; }
  querySelector() { return null; }
  /** Only what the Tab key stops at is asked for here: the buttons and boxes in the tree. */
  querySelectorAll() { return this.children.flatMap((c) => (c instanceof FakeNode ? [...(/^(button|input)$/.test(c.tag) ? [c] : []), ...c.querySelectorAll()] : [])); }
  focus() { document.activeElement = this; }
}
const body = new FakeNode("body");
const page = Object.assign(new FakeNode("document"), {
  documentElement: { lang: "en" }, body, activeElement: null,
  createElement: (tag) => new FakeNode(tag), createTextNode: (text) => text, getElementById: (id) => ({ app, toasts })[id] ?? null,
});
const app = new FakeNode("div"); // The page the dialogs are opened over.
const toasts = new FakeNode("div"); // The notices, none at first.
page.append(body);
body.append(app, toasts);
Object.assign(globalThis, {
  Node: FakeNode, document: page, window: new FakeNode("window"), innerWidth: 1280, innerHeight: 800,
  ResizeObserver: class { observe() {} disconnect() {} },
});

const { openDialog } = await import("../../boorulab/gui/static/js/core/dialog.js");
const { openPopover } = await import("../../boorulab/gui/static/js/core/popover.js");

/** A key pressed where the focus is. */
function press(key, shiftKey = false) {
  let stopped = false;
  const event = { key, shiftKey, target: document.activeElement, defaultPrevented: false,
    preventDefault() { this.defaultPrevented = true; }, stopPropagation() { stopped = true; } };
  const up = [];
  for (let e = event.target; e; e = e.parent) up.push(e);
  up.push(window);
  const ask = (nodes, capture) => {
    for (const node of nodes) {
      for (const x of [...node.heard]) if (x.name === "keydown" && x.capture === capture) x.fn(event);
      if (stopped) return;
    }
  };
  ask([...up].reverse(), true);
  if (!stopped) ask(up, false);
  return event;
}

/** The darkened areas of the dialogs open, each with its dialog in it. */
const scrims = () => body.children.filter((c) => c !== app && c !== toasts && c.attrs.tabindex !== "0");

/** A dialog with a box in it, which has the focus. */
function dialog() {
  const box = new FakeNode("input");
  const opened = { open: true, box };
  openDialog({ title: "Search", body: box, onClose: () => { opened.open = false; } });
  box.focus();
  return opened;
}

test("Escape closes a dialog, and is no one else's after it", () => {
  const d = dialog();
  const event = press("Escape");
  assert.equal(d.open, false);
  assert.equal(event.defaultPrevented, true, "no shortcut runs on it as well");
});

test("a box's open list takes the Escape that closes it, and the dialog the next", () => {
  const d = dialog();
  let list = true;
  d.box.addEventListener("keydown", (event) => { // as the search box does (search.js)
    if (event.key === "Escape" && list) { event.preventDefault(); list = false; }
  });
  press("Escape");
  assert.deepEqual([list, d.open], [false, true]);
  press("Escape");
  assert.equal(d.open, false);
});

test("a term's editor open in a dialog closes before the dialog", () => {
  const d = dialog();
  let editor = true;
  const { box } = openPopover(d.box, new FakeNode("div"), { onClose: () => { editor = false; } });
  box.focus();
  press("Escape");
  assert.deepEqual([editor, d.open], [false, true]);
  assert.equal(document.activeElement, d.box, "the focus is back in the dialog");
  press("Escape");
  assert.equal(d.open, false);
});

test("a dialog over another closes alone", () => {
  const under = dialog();
  const over = dialog();
  press("Escape");
  assert.deepEqual([over.open, under.open], [false, true]);
  press("Escape");
  assert.equal(under.open, false);
});

test("the page behind a dialog takes no keys, nor does a dialog under another", () => {
  const opener = new FakeNode("button");
  let behindWhenBack = null;
  opener.focus = () => { behindWhenBack = app.inert; document.activeElement = opener; };
  app.append(opener);
  document.activeElement = opener;
  dialog();
  const first = scrims().at(-1); // Its darkened area, the box in it.
  assert.deepEqual([app.inert, !!first.inert, !!toasts.inert], [true, false, false], "the notices stay in reach");
  dialog();
  assert.deepEqual([first.inert, !!scrims().at(-1).inert], [true, false]);
  press("Escape");
  assert.deepEqual([first.inert, app.inert], [false, true]);
  press("Escape");
  assert.equal(app.inert, false);
  assert.equal(behindWhenBack, false, "the page is in reach again before the opener has the keyboard back");
  opener.remove();
});

test("Tab goes round a dialog, and through the buttons of the notices over it", () => {
  const d = dialog(); // Its × comes first, then its box.
  press("Tab");
  const cross = document.activeElement;
  assert.notEqual(cross, d.box, "with no notice: from the last to the first");
  assert.equal(press("Tab").defaultPrevented, false, "in between, the browser goes on by itself");
  const action = new FakeNode("button"), close = new FakeNode("button");
  toasts.append(action, close);
  d.box.focus();
  press("Tab");
  assert.equal(document.activeElement, action);
  assert.equal(press("Tab").defaultPrevented, false);
  close.focus();
  press("Tab");
  assert.equal(document.activeElement, cross);
  press("Tab", true);
  assert.equal(document.activeElement, close);
  action.focus();
  press("Tab", true);
  assert.equal(document.activeElement, d.box);
  action.remove();
  close.remove();
  press("Escape");
});

/** The Tab key's stops: the elements of the page itself that take it, other than the page and notices. */
const stops = () => body.children.filter((c) => c.attrs.tabindex === "0");
/** The browser puts the keyboard on `stop`, coming from `from`: nothing, after a click on words. */
function reach(stop, from = null) {
  document.activeElement = stop;
  for (const x of stop.heard) if (x.name === "focus") x.fn({ target: stop, relatedTarget: from });
}

test("while a dialog is open the Tab key has a stop before the notices and one after the dialogs", () => {
  dialog();
  assert.equal(stops().length, 2);
  assert.deepEqual([body.children.indexOf(stops()[0]), body.children.at(-1)], [body.children.indexOf(toasts) - 1, stops()[1]]);
  dialog();
  assert.equal(body.children.at(-1), stops()[1], "after a dialog opened over it too");
  press("Escape");
  assert.equal(body.children.at(-1), stops()[1]);
  press("Escape");
  assert.equal(stops().length, 0, "none once the dialogs are closed: the page's own order is as it was");
});

test("a stop passes the keyboard on round the dialog and the notices, never out of the page", () => {
  const d = dialog(); // Its × comes first, then its box.
  const [cross] = body.children.at(-2).querySelectorAll();
  const [first, last] = stops();
  reach(first);
  assert.equal(document.activeElement, d.box, "back from before its first, as after a click on its title: its last");
  reach(last);
  assert.equal(document.activeElement, cross, "on from after its last: round to its first");
  const action = new FakeNode("button"), close = new FakeNode("button");
  toasts.append(action, close);
  reach(first);
  assert.equal(document.activeElement, d.box, "back from the first notice's words: the dialog's last, as from its button");
  reach(last);
  assert.equal(document.activeElement, action, "on: the first notice's button");
  const list = new FakeNode("button"); // Something opened from the dialog after the stop, as a menu is.
  body.append(list);
  reach(last, list);
  assert.equal(document.activeElement, d.box, "back from something after it: the dialog's last");
  const early = new FakeNode("button"); // In the page behind, before the stop.
  app.append(early);
  reach(first, early);
  assert.equal(document.activeElement, action, "on from something before it");
  for (const node of [action, close, list, early]) node.remove();
  d.box.focus();
  press("Escape");
});

test("Tab goes round from the last control that takes keys, not one in a closed section after it", () => {
  const field = new FakeNode("input"), folded = new FakeNode("input"), skipped = new FakeNode("button");
  folded.checkVisibility = () => false; // In a closed <details>: laid out, and takes no keys.
  skipped.tabIndex = -1; // Not a stop of the Tab key's either.
  const content = new FakeNode("div");
  content.append(field, folded, skipped);
  let open = true;
  openDialog({ title: "Search", body: content, onClose: () => { open = false; } });
  field.focus();
  assert.equal(press("Tab").defaultPrevented, true, "led round by the dialog, not left to the browser");
  assert.notEqual(document.activeElement, folded);
  assert.notEqual(document.activeElement, skipped);
  reach(stops()[0]);
  assert.equal(document.activeElement, field, "back from before its first: the last that takes keys");
  press("Escape");
  assert.equal(open, false);
});
