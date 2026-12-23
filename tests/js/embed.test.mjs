// The app inside ComfyUI tells it of each save that ends, once, so ComfyUI can read
// its folder lists again.
import { test } from "node:test";
import assert from "node:assert/strict";

import { savesEnding } from "../../boorulab/gui/static/js/embed.js";

test("a save that ends is told once; what had ended before the app opened is not", () => {
  const ended = savesEnding();
  const old = { id: 1, state: "done", folder: "C:/in/old" };
  const save = { id: 2, state: "running", folder: "C:/in/new" };
  const fetch = { id: 3, state: "running", folder: null };
  assert.deepEqual(ended([old, save, fetch]), []);
  assert.deepEqual(ended([old, { ...save, state: "done" }, { ...fetch, state: "done" }]), ["C:/in/new"]);
  assert.deepEqual(ended([old, { ...save, state: "done" }]), []);
  assert.deepEqual(ended([{ id: 4, state: "failed", folder: "C:/in/x" }, { id: 5, state: "cancelled", folder: "C:/in/y" }]),
    ["C:/in/y"]);
});
