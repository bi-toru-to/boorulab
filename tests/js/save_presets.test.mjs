// "Keep as a preset…" keeps the choices as they are then: the dialog goes on editing its
// own in place, and a preset sharing them would change with every later edit.
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.document = { querySelector: () => null };

const { choicesToKeep, postsToSave } = await import("../../boorulab/gui/static/js/workbench/save.js");

test("a kept preset does not change with the dialog's later edits", () => {
  const state = { dest: "downloads/a", tag_files: true, images: { max_short_side: 512 },
    tag_options: { prefixes: { artist: "@" }, steps: [{ op: "prepend", templates: ["trigger"] }] } };
  const kept = choicesToKeep(state);
  state.tag_options.prefixes.artist = "by ";
  state.tag_options.steps[0].templates.push("more");
  state.images.max_short_side = 1024;
  assert.deepEqual(kept, { tag_files: true, images: { max_short_side: 512 },
    tag_options: { prefixes: { artist: "@" }, steps: [{ op: "prepend", templates: ["trigger"] }] } });
});

test("a preset carries no folder", () => {
  assert.deepEqual(choicesToKeep({ dest: "downloads/a", subdir: "" }), { subdir: "" });
});

test("a save starts on the picked posts where several are, and on all where one is", () => {
  assert.equal(postsToSave(4, 700), "picked");
  assert.equal(postsToSave(1, 700), "all", "one may only have been clicked to look at");
  assert.equal(postsToSave(4, 700, "all"), "all");
  assert.equal(postsToSave(1, 700, "picked"), "picked");
});

test("there is nothing to choose with none picked, or every post", () => {
  assert.equal(postsToSave(0, 700), null);
  assert.equal(postsToSave(7, 7), null);
  assert.equal(postsToSave(4, null, "picked"), null, "a search still counting");
});
