// How the funnel words a count's share of the catalogue: rounded to what a reader
// needs, and "about 1 post in N" once it is under one percent.

import { test } from "node:test";
import assert from "node:assert/strict";

import { liveOrder, plainShare } from "../../boorulab/gui/static/js/workbench/funnel.js";

test("a large share is a whole percentage", () => {
  assert.deepEqual(plainShare(250, 1000), { pct: "25" });
  assert.deepEqual(plainShare(1000, 1000), { pct: "100" });
});

test("a share from 1% to 10% keeps one decimal", () => {
  assert.deepEqual(plainShare(25, 1000), { pct: "2.5" });
});

test("a small share is about 1 post in N, to two figures", () => {
  assert.deepEqual(plainShare(1, 8123), { inN: "8,100" });
  assert.deepEqual(plainShare(3, 500), { inN: "170" });
  assert.deepEqual(plainShare(1, 150), { inN: "150" });
});

test("nothing selected is none", () => {
  assert.deepEqual(plainShare(0, 1000), { pct: "0" });
});

test("a live search of a site in its own order says so, not newest first", () => {
  assert.equal(liveOrder("newest"), " (newest first)");
  assert.equal(liveOrder("oldest"), " (oldest first)");
  assert.equal(liveOrder("site"), " (in the site's own order)");
  assert.equal(liveOrder(undefined), " (newest first)");
});
