// The app inside ComfyUI tells it of each save that ends, once, so ComfyUI can read
// its folder lists again.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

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

test("ComfyUI's page knows every message the app sends it", () => {
  const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
  const sent = [...read("boorulab/gui/static/js/embed.js").matchAll(/send\(\{ type: (.+?)(?:,| \})/g)]
    .flatMap(([, types]) => [...types.matchAll(/"([\w-]+)"/g)].map(([, type]) => type));
  assert.deepEqual([...new Set(sent)].sort(), ["drag-cancel", "drag-end", "drag-move", "drag-start", "hide", "saved", "use"]);
  const page = read("comfyui/web/boorulab.js");
  const known = [...page.matchAll(/message\.type === "([\w-]+)"/g)].map(([, type]) => type);
  assert.match(page, /message\.type\.startsWith\("drag-"\)/);
  assert.deepEqual(sent.filter((type) => !type.startsWith("drag-") && !known.includes(type)), []);
});
