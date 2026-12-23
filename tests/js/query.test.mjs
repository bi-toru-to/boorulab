// The Workbench's query: search text split as the server splits it, terms written back
// quoted where they must be, and the controller that keeps text, chips and results in
// step -- driven here by a stand-in server.
import { test } from "node:test";
import assert from "node:assert/strict";

import { Store } from "../../boorulab/gui/static/js/core/store.js";
import { metaTerm, QueryController, remember, tokens } from "../../boorulab/gui/static/js/workbench/query.js";

test("tokens keep a quoted value whole", () => {
  assert.deepEqual(tokens('cat -dog pool:"my pool" ~a'), ["cat", "-dog", 'pool:"my pool"', "~a"]);
  assert.deepEqual(tokens("   "), []);
});

test("a metatag value is quoted when it holds a space or a quote", () => {
  assert.equal(metaTerm("rating", "safe"), "rating:safe");
  assert.equal(metaTerm("pool", "my pool"), 'pool:"my pool"');
  assert.equal(metaTerm("pool", 'a"b', { exclude: true }), '-pool:"a\\"b"');
});

/** A controller on a server that parses each word into a tag and finds `count` posts. */
function controller({ count = 2 } = {}) {
  const asked = [];
  const api = {
    async op(name, payload) {
      asked.push(name);
      if (name === "parse") {
        const words = payload.text.split(/\s+/).filter(Boolean);
        return { query: words.length ? { require: words.join(", ") } : {},
          terms: words.map((w) => ({ text: w })), problems: [] };
      }
      if (name === "count") return { count, total: 10, diagnostics: [] };
      if (name === "page") {
        const posts = Array.from({ length: Math.min(count, payload.limit) },
          (_, i) => ({ id: payload.offset + i + 1, md5: `m${i}` }));
        return { posts, has_more: false, referrer: "" };
      }
      throw new Error(`unexpected ${name}`);
    },
  };
  const store = new Store({ db: "main" });
  const app = { store, api, settings: { search_delay: 0, page_size: 60, open_with: "blank" },
    saveSettings: async () => {}, sorted: () => [] };
  return { query: new QueryController(app), store, asked };
}

test("searching reads the text, counts and shows the first page", async () => {
  const { query, store, asked } = controller();
  await query.setText("cat solo", { now: true });
  await query.settled;
  assert.deepEqual(store.get("query"), { require: "cat, solo" });
  assert.equal(store.get("count"), 2);
  assert.deepEqual(store.get("posts").map((p) => p.id), [1, 2]);
  assert.equal(store.get("idle"), false);
  assert.deepEqual(asked, ["parse", "count", "page"]);
});

test("text that comes back to the query shown searches nothing again", async () => {
  const { query, asked } = controller();
  await query.setText("cat", { now: true });
  await query.settled;
  await query.setText("cat", { now: true });
  await query.settled;
  assert.deepEqual(asked, ["parse", "count", "page", "parse"]);
});

test("terms are added, replaced in another mode and removed", async () => {
  const { query, store } = controller();
  await query.setText("cat dog", { now: true });
  await query.addTerm("-dog");
  assert.equal(store.get("text"), "cat -dog");
  await query.replaceTerm("cat", "");
  assert.equal(store.get("text"), "-dog");
  await query.onlyThese([3, 4]);
  assert.equal(store.get("text"), "-dog id:3,4");
});

test("a save is told the picked posts by id, and by site and id over several sites", () => {
  const { query, store } = controller();
  store.set({ posts: [{ id: 3, md5: "a" }, { id: 4, md5: "b" }], picked: new Set([4]) });
  assert.deepEqual(query.pickedNames(), ["4"]);
  // Two sites' post 3: another picture on each. One without an md5 is named like the rest.
  store.set({ alsoDbs: ["two"], picked: new Set(["one:3", "two:3", "two:5"]),
    posts: [{ db: "one", id: 3, md5: "a" }, { db: "two", id: 3, md5: "c" }, { db: "two", id: 5, md5: null }] });
  assert.deepEqual(query.pickedNames(), ["one:3", "two:3", "two:5"]);
  store.set({ picked: undefined });
  assert.deepEqual(query.pickedNames(), []);
});

test("undo and redo walk the searches made", async () => {
  const { query, store } = controller();
  await query.setText("cat", { now: true });
  await query.settled;
  await query.setText("dog", { now: true });
  await query.settled;
  assert.ok(query.canUndo && !query.canRedo);
  const dogAt = query.changedAt;
  query.undo();
  assert.ok(query.changedAt < dogAt); // now when cat was searched
  await query.settled;
  assert.equal(store.get("text"), "cat");
  assert.ok(query.canRedo);
  query.redo();
  assert.ok(query.changedAt > dogAt);
  await query.settled;
  assert.equal(store.get("text"), "dog");
});

test("a term that cannot be read stops the search and says why", async () => {
  const { query, store, asked } = controller();
  query.app.api.op = async (name) => {
    asked.push(name);
    return { query: {}, terms: [], problems: [{ severity: "error", message: "score:>>1 is unreadable",
      field_path: ["min_score"] }] };
  };
  await query.setText("score:>>1", { now: true });
  await query.settled;
  assert.match(store.get("error").message, /Not searched: score:>>1/);
  assert.deepEqual(store.get("error").fieldPath, ["min_score"]);
  assert.deepEqual(asked, ["parse"]);
});

test("a recent search comes first, once, and the list stays short", () => {
  assert.deepEqual(remember(["cat", "dog"], " dog "), ["dog", "cat"]);
  assert.deepEqual(remember(["cat"], "  "), ["cat"]);
  assert.deepEqual(remember(["a", "b", "c"], "d", 3), ["d", "a", "b"]);
});

test("several sites are shaped together until that is unticked", () => {
  const { query, store } = controller();
  store.set({ alsoDbs: ["two"] });
  assert.equal(query.sitesArgs.shape_across, true);
  store.set({ shapeAcross: false });
  assert.equal(query.sitesArgs.shape_across, false);
  store.set({ shapeAcross: true });
  assert.equal(query.sitesArgs.shape_across, true);
});
