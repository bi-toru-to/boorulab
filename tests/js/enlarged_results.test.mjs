// An enlarged post goes through the results it was opened over, also when a search replaces
// them behind it: one typed in the search box just before, whose pause ran out after the post
// was opened, left its arrows doing nothing, as its list was then the new search's.
import { test } from "node:test";
import assert from "node:assert/strict";
import { Store } from "../../boorulab/gui/static/js/core/store.js";
import { resultsOf } from "../../boorulab/gui/static/js/workbench/lightbox.js";

const rows = (from, n) => Array.from({ length: n }, (_, i) => ({ id: from + i }));
const page = () => new Store({ db: "sample", revision: 3, posts: rows(1, 15), count: 40, hasMore: true,
  offset: 15, referrer: "https://sample.test/" });

test("while the page shows the results it was opened over, it goes through them, more pages included", () => {
  const store = page();
  const results = resultsOf(store, 1);
  assert.equal(results.now().posts.length, 15);
  store.set({ posts: [...store.get("posts"), ...rows(16, 15)], offset: 30 }); // A further page.
  assert.equal(results.now().posts.length, 30);
  assert.equal(results.now().hasMore, true);
  assert.equal(results.shown(), true);
});

test("another search's results landing behind it leave it its own, with no more pages", () => {
  const store = page();
  const results = resultsOf(store, 1);
  store.set({ revision: 4, posts: [], offset: 0, hasMore: false, count: null }); // A new search starts,
  store.set({ posts: [], count: 0 }); // and finds nothing.
  assert.equal(results.shown(), false);
  assert.deepEqual(results.now().posts.map((p) => p.id), rows(1, 15).map((p) => p.id));
  assert.equal(results.now().count, 40);
  assert.equal(results.now().hasMore, false, "its further pages are not the page's to load");
  assert.equal(results.now().referrer, "https://sample.test/");
  store.set({ revision: 5, posts: rows(100, 60), count: 60, hasMore: true }); // And one that finds some.
  assert.equal(results.now().posts[0].id, 1);
  assert.equal(results.now().hasMore, false);
});

test("a post not among the page's results opens nothing", () => {
  assert.equal(resultsOf(page(), 99), null);
});
