// A notice stands at the window's bottom right, but never on a dialog's main button: it goes
// to the bottom left instead, or over the dialog's title, where it is made no higher than that.
import { test } from "node:test";
import assert from "node:assert/strict";

const W = 1280, H = 800;
/** Something in the page at [left, top, right, bottom], in `dialog` or in the page behind it. */
const thing = (at, dialog = null, isControl = true) => ({ at, dialog, closest() { return isControl ? this : null; } });
const within = ([l, t, r, b], x, y) => x >= l && x < r && y >= t && y < b;

let things = [], dialogs = [], ticks = [];
globalThis.document = {
  querySelectorAll: () => dialogs,
  // The notices are on top, as in the page.
  elementsFromPoint: (x, y) => [box, ...things.filter((c) => within(c.at, x, y))],
};
globalThis.setInterval = (fn) => ticks.push(fn);
globalThis.clearInterval = () => { ticks = []; };

/** The notices, 387 by 39 pixels or as wide as `wide` and as high as `high`, 16 from the corner
 * their place names; in one line always 39 high, and never wider than they are let be. */
let high = 39, wide = 387, cut = false;
const words = { textContent: "Written into C:/a long path.", clientWidth: 350, get scrollWidth() { return cut ? 900 : 350; } };
const notice = { dataset: { kind: "ok" }, firstElementChild: words };
const box = {
  dataset: {}, childElementCount: 1, children: [notice], contains: (el) => el === box,
  style: { setProperty(name, value) { this[name] = value; }, removeProperty(name) { delete this[name]; } },
  getBoundingClientRect() {
    const [y, x] = (this.dataset.place ?? "bottom-right").split("-");
    const height = x === "line" ? 39 : high;
    const width = Math.min(wide, parseInt(this.style["max-width"] ?? wide, 10));
    const left = x === "right" ? W - 16 - width : 16, top = y === "top" ? 16 : H - 16 - height;
    return { left, top, right: left + width, bottom: top + height };
  },
};
const { noticePlace, placeNotices, watchNotices } = await import("../../boorulab/gui/static/js/core/notices.js");

const FAR = [1220, 17, 1246, 43]; // The close button of a dialog as wide as the window.
function page({ controls = [], others = [], close = FAR } = {}) {
  const [left, top, right, bottom] = close;
  const dialog = { contains: (el) => el.dialog === dialog,
    querySelector: () => ({ getBoundingClientRect: () => ({ left, top, right, bottom }) }) };
  things = [...others, ...controls.map((at) => thing(at, dialog)), thing(close, dialog)];
  dialogs = [dialog]; ticks = []; box.dataset = {}; box.childElementCount = 1; high = 39; wide = 387; cut = false;
  box.style.removeProperty("max-width");
  return dialog;
}
const REWRITE = [852, 745, 922, 771]; // Where "Rewrite" is in a window 1280 by 800.
const placed = () => { placeNotices(box); return box.dataset.place; };

test("a place is kept while it is free, else the first free one, else one line over the title", () => {
  const only = (...places) => (place) => places.includes(place);
  assert.equal(noticePlace("bottom-left", only("bottom-right", "bottom-left")), "bottom-left");
  assert.equal(noticePlace("top-left", only("bottom-right", "bottom-left")), "bottom-right");
  assert.equal(noticePlace("bottom-right", only()), "top-line");
  assert.equal(noticePlace("top-line", only()), "top-line");
  assert.equal(noticePlace("top-line", only("top-left", "top-line")), "top-left", "whole again where there is room");
});

test("a dialog's button at the bottom right sends the notice to the bottom left", () => {
  page({ controls: [REWRITE] });
  assert.equal(placed(), "bottom-left");
});

test("with controls at both bottom corners it goes over the title", () => {
  page({ controls: [REWRITE, [100, 750, 200, 776]] });
  assert.equal(placed(), "top-left");
});

test("a notice too high for the title's place is one line there, and says the whole when pointed at", () => {
  const WHICH = [100, 118, 436, 142]; // The Save window's first choice, below its title.
  page({ controls: [REWRITE, [100, 750, 200, 776], WHICH] });
  assert.equal(placed(), "top-left", "a low one is over the title as it is");
  high = 140; cut = true;
  assert.equal(placed(), "top-line");
  assert.equal(notice.dataset.tip, words.textContent);
  cut = false;
  placed();
  assert.ok(!("tip" in notice.dataset), "one that is whole in its line has nothing to add");
  cut = true;
  placed();
  dialogs = []; // Closed: back at the bottom right, and whole.
  assert.equal(placed(), "bottom-right");
  assert.ok(!("tip" in notice.dataset));
});

test("over a title the notices end before the dialog's close button, wherever it is", () => {
  const BOTH = [REWRITE, [100, 750, 200, 776]]; // A control at each bottom corner.
  const NARROW = [471, 17, 497, 43]; // The button of a dialog narrowed by hand to 320 pixels, in a window 700 wide.
  page({ controls: BOTH, close: NARROW });
  wide = 500; high = 90;
  assert.equal(placed(), "top-left", "whole, beside the button");
  assert.equal(box.style["max-width"], "447px");
  assert.ok(box.getBoundingClientRect().right <= 471 - 8);
  page({ controls: [...BOTH, [100, 100, 436, 124]], close: NARROW });
  wide = 500; high = 140;
  assert.equal(placed(), "top-line", "in one line too");
  assert.equal(box.style["max-width"], "447px");
  placed();
  assert.equal(box.style["max-width"], "447px", "and at each later look");
  dialogs = [];
  assert.equal(placed(), "bottom-right");
  assert.equal(box.style["max-width"], undefined, "as wide as ever once the dialog is closed");
  page({ controls: BOTH });
  wide = 500;
  assert.equal(placed(), "top-left");
  assert.equal(box.style["max-width"], undefined, "a button the notices do not reach narrows nothing");
  page({ close: NARROW });
  wide = 500;
  assert.equal(placed(), "bottom-right");
  assert.equal(box.style["max-width"], undefined, "nor does one they are not beside");
});

test("a control is seen however little of it the notice would cover", () => {
  for (const at of [[0, 0, W - 16 - 387 + 2, H], [0, 0, W, H - 16 - 39 + 2], [W - 18, 0, W, H], [0, H - 18, W, H]]) {
    page({ controls: [at] });
    assert.notEqual(placed(), "bottom-right", `${at}`);
  }
});

test("text in a dialog, and the page behind it, do not move a notice", () => {
  page({ others: [thing(REWRITE), thing(REWRITE, {}, false)] });
  assert.equal(placed(), "bottom-right");
});

test("with two dialogs open, the one on top counts", () => {
  const under = page({ controls: [REWRITE] });
  dialogs = [under, { contains: () => false }];
  assert.equal(placed(), "bottom-right");
});

test("the place is looked at again while a notice is up, and forgotten after the last", () => {
  const dialog = page();
  watchNotices(box);
  watchNotices(box);
  assert.equal(ticks.length, 1, "one watch for all notices");
  assert.equal(box.dataset.place, "bottom-right");
  things = [thing(REWRITE, dialog)]; // Scrolled to the dialog's end.
  ticks[0]();
  assert.equal(box.dataset.place, "bottom-left");
  dialogs = []; // Closed.
  ticks[0]();
  assert.equal(box.dataset.place, "bottom-right");
  dialogs = [dialog];
  ticks[0]();
  box.childElementCount = 0;
  ticks[0]();
  assert.deepEqual([box.dataset.place, ticks.length], [undefined, 0]);
});
