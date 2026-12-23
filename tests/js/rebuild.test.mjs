// "Rebuild everything" closes the database for minutes: it asks before it starts.

import { test } from "node:test";
import assert from "node:assert/strict";

import { rebuildEverything } from "../../boorulab/gui/static/js/core.js";

function app({ fails = false } = {}) {
  const calls = [], toasts = [];
  return { calls, toasts,
    api: { async op(name, payload) { calls.push([name, payload]); if (fails) throw new Error("busy"); return { id: 1 }; } },
    toast: (text, kind) => toasts.push([text, kind]) };
}

test("nothing is rebuilt until it is confirmed", async () => {
  const a = app();
  let asked = null;
  const started = await rebuildEverything(a, "main", async (dialog) => { asked = dialog; return false; });
  assert.equal(started, false);
  assert.deepEqual(a.calls, []);
  assert.deepEqual(a.toasts, []);
  // What it says first: which database, that it is closed meanwhile, and how long.
  assert.match(asked.title, /main/);
  assert.match(asked.body, /closed meanwhile/);
  assert.match(asked.body, /minutes/);
});

test("confirmed, every table is rebuilt", async () => {
  const a = app();
  assert.equal(await rebuildEverything(a, "main", async () => true), true);
  assert.deepEqual(a.calls, [["database_build", { db: "main", force: true }]]);
  assert.equal(a.toasts[0][1], "ok");
});

test("a rebuild that cannot start says why", async () => {
  const a = app({ fails: true });
  await rebuildEverything(a, "main", async () => true);
  assert.deepEqual(a.toasts, [["busy", "error"]]);
});
