// The results' keys: the posts are one Tab stop, the arrow keys move between them,
// Enter enlarges and Space picks.
import { test } from "node:test";
import assert from "node:assert/strict";

const { moved, postKeys } = await import("../../boorulab/gui/static/js/workbench/post_keys.js");

test("the arrow keys move by one post or one row, Home and End to the ends", () => {
  // 10 posts, 4 to a row: rows 0-3, 4-7, 8-9.
  assert.equal(moved("ArrowRight", 0, 10, 4), 1);
  assert.equal(moved("ArrowLeft", 4, 10, 4), 3); // back over the row's start
  assert.equal(moved("ArrowDown", 1, 10, 4), 5);
  assert.equal(moved("ArrowUp", 5, 10, 4), 1);
  assert.equal(moved("Home", 7, 10, 4), 0);
  assert.equal(moved("End", 2, 10, 4), 9);
});

test("a key that has nowhere to go moves nothing", () => {
  assert.equal(moved("ArrowLeft", 0, 10, 4), null);
  assert.equal(moved("ArrowRight", 9, 10, 4), null);
  assert.equal(moved("ArrowUp", 2, 10, 4), null);
  assert.equal(moved("ArrowDown", 8, 10, 4), null); // already on the last row
  assert.equal(moved("Home", 0, 10, 4), null);
  assert.equal(moved("a", 3, 10, 4), null);
  assert.equal(moved("ArrowDown", 0, 0, 4), null);
});

test("down from above a short last row lands on its last post", () => {
  assert.equal(moved("ArrowDown", 6, 10, 4), 9); // nothing under the third column
  assert.equal(moved("ArrowDown", 4, 10, 4), 8);
});

test("in a table the up and down keys move, left and right are left alone", () => {
  assert.equal(moved("ArrowDown", 2, 5, 1), 3);
  assert.equal(moved("ArrowUp", 2, 5, 1), 1);
  assert.equal(moved("ArrowRight", 2, 5, 1), null);
  assert.equal(moved("ArrowLeft", 2, 5, 1), null);
});

// A list of posts, as much of the page as the keys need. `onMore(page)` runs when the
// keys ask for more posts. A post taken off the page can't take the focus, as in a browser.
function page(count, { columns = 4, tag = "BUTTON", onMore = () => {} } = {}) {
  const listeners = {};
  const items = Array.from({ length: count }, (_, at) => ({
    tagName: tag, tabIndex: -1, isConnected: true, key: `p${at}`,
    closest: () => items[at],
    getBoundingClientRect: () => ({ top: Math.floor(at / columns) * 100 }),
    focus() { if (!this.isConnected) return; list.focused = this; listeners.focusin({ target: this }); },
  }));
  const list = {
    focused: null, current: null,
    addEventListener: (name, fn) => { listeners[name] = fn; },
    querySelectorAll: () => items.filter((item) => item.isConnected),
    contains: (el) => items.includes(el),
  };
  const done = [];
  const keys = postKeys(list, { item: "button", keyOf: (el) => el.key, current: () => list.current,
    more: () => { done.push(["more"]); onMore(self); },
    enlarge: (key) => done.push(["enlarge", key]), pick: (key) => done.push(["pick", key]) });
  const press = (key, on, more = {}) => {
    const event = { key, target: on, prevented: false, preventDefault() { this.prevented = true; }, ...more };
    listeners.keydown(event);
    return event;
  };
  const stops = () => items.filter((item) => item.isConnected && item.tabIndex === 0).map((item) => item.key);
  const self = { list, items, keys, press, done, stops };
  return self;
}

/** Draw every post afresh, as the table does on any change: new elements for the same
 * posts, the focus back on the post that had it. */
function drawAgain({ items, keys, list }) {
  const focused = items.includes(list.focused);
  for (const [at, old] of items.entries()) {
    old.isConnected = false;
    items[at] = { ...old, isConnected: true, tabIndex: -1 };
  }
  keys.refresh({ focus: focused });
}

test("the posts are one Tab stop: the selected post, else the first", () => {
  const first = page(6);
  first.keys.refresh();
  assert.deepEqual(first.stops(), ["p0"]);
  const selected = page(6);
  selected.list.current = selected.items[3];
  selected.keys.refresh();
  assert.deepEqual(selected.stops(), ["p3"]);
});

test("other results start at their own first post, not where the last ones were left", () => {
  const { items, keys, stops } = page(6);
  keys.refresh();
  items[4].focus();
  // A new search: every post is another, though one has the key the focus was on.
  for (const item of items) item.isConnected = false;
  items.splice(0, items.length, ...items.map((old) => ({ ...old, isConnected: true, tabIndex: -1 })));
  keys.reset();
  keys.refresh();
  assert.deepEqual(stops(), ["p0"]);
});

test("an arrow key moves the focus and the Tab stop with it", () => {
  const { items, keys, press, stops, list } = page(10);
  keys.refresh();
  const event = press("ArrowDown", items[1]);
  assert.equal(list.focused, items[5]);
  assert.ok(event.prevented); // the page doesn't scroll as well
  assert.deepEqual(stops(), ["p5"]);
  assert.equal(press("ArrowUp", items[0]).prevented, false); // nowhere to go: the key is the page's
});

test("a key that reaches the last row asks for the posts after it", () => {
  // 10 posts, 4 to a row: the last row starts at the seventh place counted back.
  const { items, press, done } = page(10);
  press("ArrowRight", items[0]);
  press("ArrowDown", items[0]);
  press("ArrowLeft", items[9]); // back from the end: nothing to fetch
  assert.deepEqual(done, []);
  press("ArrowDown", items[2]); // to the sixth place, in the last four
  press("End", items[0]);
  press("ArrowRight", items[9]); // nowhere to go yet: the next page is asked for
  assert.deepEqual(done, [["more"], ["more"], ["more"]]);
});

test("End and Down reach the last row though asking for more draws the list again", () => {
  // The table draws every row afresh on any change, and asking for more posts changes
  // one at once (the loading bar): the row the focus was going to is gone by then.
  const rows = page(6, { columns: 1, tag: "TR", onMore: drawAgain });
  rows.keys.refresh();
  rows.items[0].focus();
  assert.ok(rows.press("End", rows.items[0]).prevented);
  assert.equal(rows.list.focused.key, "p5");
  assert.equal(rows.list.focused, rows.items[5]); // the element drawn, not the one before
  assert.deepEqual(rows.stops(), ["p5"]);
  rows.items[3].focus();
  rows.press("ArrowDown", rows.items[3]);
  rows.press("ArrowDown", rows.items[4]);
  assert.equal(rows.list.focused.key, "p5");
  assert.deepEqual(rows.done, [["more"], ["more"]]);
});

test("Enter enlarges the post and Space picks it", () => {
  const rows = page(3, { columns: 1, tag: "TR" });
  assert.ok(rows.press("Enter", rows.items[1]).prevented);
  assert.ok(rows.press(" ", rows.items[2]).prevented);
  assert.deepEqual(rows.done, [["enlarge", "p1"], ["pick", "p2"]]);
  // A button's own Space is its click, which picks: only Enter is taken from it.
  const tiles = page(3);
  assert.ok(tiles.press("Enter", tiles.items[0]).prevented);
  assert.equal(tiles.press(" ", tiles.items[0]).prevented, false);
  assert.deepEqual(tiles.done, [["enlarge", "p0"]]);
});

test("keys held with Ctrl or Alt are someone else's", () => {
  const { items, press, done, list } = page(6);
  press("ArrowRight", items[0], { ctrlKey: true });
  press("Enter", items[0], { altKey: true });
  assert.equal(list.focused, null);
  assert.deepEqual(done, []);
});

test("a list drawn again keeps its Tab stop, and the focus if it had it, on the same post", () => {
  const { items, keys, list, stops } = page(6);
  keys.refresh();
  items[2].focus();
  // The view draws its rows afresh: new elements for the same posts.
  const old = items[2];
  old.isConnected = false;
  items[2] = { ...old, isConnected: true, tabIndex: -1, closest: () => items[2],
    focus() { list.focused = this; } };
  keys.refresh({ focus: true });
  assert.deepEqual(stops(), ["p2"]);
  assert.equal(list.focused, items[2]);
});
