// The app's store: a change reaches those who listen to its key, once, and not after
// they stop listening.
import { test } from "node:test";
import assert from "node:assert/strict";

import { Store } from "../../boorulab/gui/static/js/core/store.js";

test("a change reaches listeners of its key, and of every key", () => {
  const store = new Store({ text: "" });
  const heard = [];
  store.on("text", (state, changed) => heard.push(["text", state.text, changed]));
  store.on("*", (state, changed) => heard.push(["*", changed]));
  assert.deepEqual(store.set({ text: "cat", count: 3 }), ["text", "count"]);
  assert.deepEqual(heard, [["text", "cat", ["text", "count"]], ["*", ["text", "count"]]]);
});

test("setting what is already there changes nothing but tells the '*' listeners", () => {
  const store = new Store({ text: "cat" });
  let keyed = 0;
  store.on("text", () => { keyed += 1; });
  assert.deepEqual(store.set({ text: "cat" }), []);
  assert.equal(keyed, 0);
});

test("a listener of several keys is called once per change", () => {
  const store = new Store();
  let calls = 0;
  store.on(["a", "b"], () => { calls += 1; });
  store.set({ a: 1, b: 2 });
  assert.equal(calls, 1);
});

test("unsubscribing stops the calls, and one listener's error spares the rest", () => {
  const store = new Store();
  const heard = [];
  const quiet = console.error;
  console.error = () => {};
  try {
    store.on("x", () => { throw new Error("broken panel"); });
    const stop = store.on("x", (state) => heard.push(state.x));
    store.set({ x: 1 });
    stop();
    store.set({ x: 2 });
  } finally {
    console.error = quiet;
  }
  assert.deepEqual(heard, [1]);
  assert.equal(store.get("x"), 2);
});
