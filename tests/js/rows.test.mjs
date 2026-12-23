// Rows of a several-site search: two sites' posts can share an id, so picking, showing
// and leaving out go by site and id, and each row's files are asked for as its own site
// wants. A one-site search still knows its rows by id alone.
import { test } from "node:test";
import assert from "node:assert/strict";

class FakeElement {
  constructor() {
    this.classList = { add: () => {}, toggle: () => {} };
    this.dataset = {};
    this.style = { setProperty: () => {} };
  }
  setAttribute() {}
  addEventListener() {}
  append() {}
}
globalThis.Node = FakeElement;
globalThis.document = {
  querySelector: () => null,
  documentElement: { lang: "en" },
  createElement: () => new FakeElement(),
  createTextNode: (text) => text,
  addEventListener: () => {},
};
globalThis.window = { addEventListener: () => {}, matchMedia: () => ({ matches: false, addEventListener: () => {} }) };

const { asKey, idsOf, keyOf, referrerOf, rowOf } = await import("../../boorulab/gui/static/js/workbench/rows.js");
const { pickPost } = await import("../../boorulab/gui/static/js/workbench/views.js");

/** The store of an app, as far as picking needs it. */
function fakeApp(posts) {
  const state = { posts, picked: new Set(), selected: null, pickAnchor: null };
  return { state, store: { get: (key) => state[key], set: (next) => Object.assign(state, next) } };
}

// Three sites each with a post 3, and two with a post 4: all different pictures.
const MERGED = [
  { db: "three", id: 3, md5: "h", referrer: "origin" },
  { db: "two", id: 4, md5: "g", referrer: "" },
  { db: "two", id: 3, md5: "f", referrer: "" },
  { db: "one", id: 4, md5: "d", referrer: "origin" },
  { db: "one", id: 3, md5: "c", referrer: "origin" },
];

test("a row of several sites is known by its site and id; of one site, by its id", () => {
  assert.equal(keyOf({ id: 3 }), 3);
  assert.equal(keyOf({ db: "two", id: 3 }), "two:3");
  assert.equal(new Set(MERGED.map(keyOf)).size, MERGED.length);
  assert.equal(asKey("3"), 3); // as an element's data-id gives it back
  assert.equal(asKey("two:3"), "two:3");
  assert.equal(rowOf(MERGED, "two:3").md5, "f");
  assert.equal(rowOf([{ id: 3, md5: "x" }], 3).md5, "x");
  assert.deepEqual(idsOf(MERGED, ["two:3", "one:4"]), [3, 4]);
});

test("picking one of three posts that share an id picks that one", () => {
  const app = fakeApp(MERGED);
  pickPost(app, keyOf(MERGED[2]));
  assert.deepEqual([...app.state.picked], ["two:3"]);
  assert.equal(app.state.selected, "two:3");
  // Ctrl adds another site's post of the same id, and only it.
  pickPost(app, keyOf(MERGED[4]), { ctrlKey: true });
  assert.deepEqual([...app.state.picked], ["two:3", "one:3"]);
  // Shift picks the run between, each row once.
  pickPost(app, keyOf(MERGED[0]));
  pickPost(app, keyOf(MERGED[3]), { shiftKey: true });
  assert.deepEqual([...app.state.picked], ["three:3", "two:4", "two:3", "one:4"]);
});

test("a one-site search still picks by id", () => {
  const app = fakeApp([{ id: 3 }, { id: 4 }, { id: 5 }]);
  pickPost(app, 4);
  assert.deepEqual([...app.state.picked], [4]);
  assert.equal(app.state.selected, 4);
});

test("a row's files are asked for as its own site wants", () => {
  // Several sites: the page has no referrer of its own; each row says its site's.
  assert.equal(referrerOf({ referrer: "origin" }, undefined), "origin");
  assert.equal(referrerOf({ referrer: "" }, "origin"), "no-referrer");
  // One site: the page's.
  assert.equal(referrerOf({}, "origin"), "origin");
  assert.equal(referrerOf({}, ""), "no-referrer");
  assert.equal(referrerOf(undefined, undefined), "no-referrer");
});
