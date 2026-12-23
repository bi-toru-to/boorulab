// What a thumbnail says of its post: each label's text, icon and level, in the labels'
// order, with what a post lacks left out.

import { test } from "node:test";
import assert from "node:assert/strict";

import { TILE_LABELS, DEFAULT_TILE_LABELS, tileLabels } from "../../boorulab/gui/static/js/workbench/tile_labels.js";

const post = { id: 123, rating: "safe", rating_code: "s", rating_level: "general", score: -4, fav_count: 15000,
  media: "video", ext: "webm", width: 1920, height: 1080, file_size: 2500000, created_at: "2024-05-06T10:00:00",
  attrs: { pools: ["Cat_Comic_by_Alpha", "Mixed_Pool"] } };
const all = TILE_LABELS.map((l) => l.id);

test("every label says what it should, in the labels' order", () => {
  const said = Object.fromEntries(tileLabels(post, TILE_LABELS, all).map((l) => [l.id, l]));
  assert.deepEqual(Object.keys(said), all);
  assert.equal(said.id.text, "123");
  assert.equal(said.rating.text, "S");
  assert.equal(said.rating.level, "general");
  assert.equal(said.score.icon, "score-down");
  assert.equal(said.favorites.icon, "favorites");
  assert.equal(said.media.text, "video");
  assert.equal(said.media.icon, "media-video");
  assert.ok(said.media.iconReplaces);
  assert.equal(said.pool.text, "Cat Comic by Alpha"); // its first pool, without a pool search
  assert.equal(said.type.text, "WEBM");
  assert.equal(said.pixels.text, "1920×1080");
  assert.equal(said.uploaded.text, "2024-05-06");
});

test("only the chosen labels show, and the default is the grid as it was", () => {
  assert.deepEqual(DEFAULT_TILE_LABELS, ["score", "media"]);
  assert.deepEqual(tileLabels(post, TILE_LABELS, undefined).map((l) => l.id), ["score", "media"]);
  assert.deepEqual(tileLabels(post, TILE_LABELS, ["favorites", "id"]).map((l) => l.id), ["id", "favorites"]);
});

test("what a post lacks is left out, and a failing label does not stop the rest", () => {
  const still = { id: 7, rating: "explicit", score: 3, media: "image" };
  const said = tileLabels(still, [...TILE_LABELS, { id: "broken", text: () => { throw new Error("no"); } }],
    [...all, "broken"]);
  assert.deepEqual(said.map((l) => l.id), ["id", "rating", "score"]);
  assert.equal(said.find((l) => l.id === "rating").text, "E");
  assert.equal(said.find((l) => l.id === "rating").level, null);
  assert.equal(said.find((l) => l.id === "score").icon, "score");
});

test("a media kind without an icon is written out", () => {
  const [media] = tileLabels({ id: 1, media: "other" }, TILE_LABELS, ["media"]);
  assert.equal(media.icon, null);
  assert.equal(media.iconReplaces, false);
});

test("the pool a post was found through wins, and a label says what it reads", () => {
  const found = { id: 1, attrs: { pool: "Dog_Collection", pools: ["Cat_Comic", "Dog_Collection"] } };
  assert.equal(tileLabels(found, TILE_LABELS, ["pool"])[0].text, "Dog Collection");
  assert.deepEqual(TILE_LABELS.find((l) => l.id === "pool").attributes, ["pool", "pools"]);
  assert.equal(tileLabels({ id: 2, attrs: { pools: [] } }, TILE_LABELS, ["pool"]).length, 0);
});

test("a page asks for the attributes of the labels chosen and offered", async () => {
  const { tileAttributes } = await import("../../boorulab/gui/static/js/workbench/tile_labels.js");
  const app = (hasPools, chosen) => ({ settings: { tile_labels: chosen }, catalog: { has_pools: hasPools },
    sorted: () => TILE_LABELS });
  assert.deepEqual(tileAttributes(app(true, ["score", "pool"])), ["pool", "pools"]);
  assert.deepEqual(tileAttributes(app(false, ["score", "pool"])), []); // no pools: no Pool label
  assert.deepEqual(tileAttributes(app(true, ["score"])), []);
});
