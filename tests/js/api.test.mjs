// The page's one way to the server: an operation is a POST with the run's token, a
// failure is an ApiError carrying the server's field path, and the job stream reconnects
// after a drop. The browser's document, fetch and WebSocket are stood in for here.
import { test } from "node:test";
import assert from "node:assert/strict";

const classes = new Set();
globalThis.document = {
  querySelector: (selector) => (selector.includes("boorulab-token") ? { content: "tok" } : null),
  body: { classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c) } },
};
globalThis.location = { protocol: "http:", host: "127.0.0.1:8621" };

const { ApiError, events, op } = await import("../../boorulab/gui/static/js/core/api.js");

function answer(status, body) {
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init });
    return { ok: status < 400, status, json: async () => body };
  };
  return calls;
}

test("an operation posts JSON with the token and its channel", async () => {
  const calls = answer(200, { count: 3 });
  assert.deepEqual(await op("count", { db: "main" }, { channel: "count", urgent: true }),
    { count: 3 });
  const { url, init } = calls[0];
  assert.equal(url, "/api/op/count");
  assert.equal(init.method, "POST");
  assert.equal(init.headers["X-BooruLab-Token"], "tok");
  assert.equal(init.headers["X-BooruLab-Channel"], "count");
  assert.equal(init.headers["X-BooruLab-Priority"], "high");
  assert.deepEqual(JSON.parse(init.body), { db: "main" });
  assert.ok(!classes.has("is-fetching"), "the waiting line is gone once the call ends");
});

test("an operation's name is escaped into the path", async () => {
  const calls = answer(200, {});
  await op("a/b");
  assert.equal(calls[0].url, "/api/op/a%2Fb");
});

test("a refusal is an ApiError with the server's field path", async () => {
  answer(400, { type: "ConfigError", message: "min_score must be a number",
    field_path: ["query", "min_score"] });
  await assert.rejects(op("count"), (err) => {
    assert.ok(err instanceof ApiError);
    assert.equal(err.status, 400);
    assert.equal(err.message, "min_score must be a number");
    assert.deepEqual(err.fieldPath, ["query", "min_score"]);
    return true;
  });
  answer(500, null);
  await assert.rejects(op("count"), /request failed \(500\)/);
});

test("the job stream passes messages on and reconnects after a drop", async (t) => {
  const sockets = [];
  globalThis.WebSocket = class {
    constructor(url) { this.url = url; sockets.push(this); }
    close() { this.closed = true; }
  };
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const heard = [];
  const states = [];
  const stop = events((m) => heard.push(m), (s) => states.push(s));
  assert.equal(sockets[0].url, "ws://127.0.0.1:8621/api/events?token=tok");
  sockets[0].onopen();
  sockets[0].onmessage({ data: JSON.stringify({ type: "job", job: { id: 1 } }) });
  sockets[0].onclose();
  t.mock.timers.tick(1000);
  assert.equal(sockets.length, 2, "a dropped stream is opened again");
  stop();
  assert.ok(sockets[1].closed);
  sockets[1].onclose();
  t.mock.timers.tick(10_000);
  assert.equal(sockets.length, 2, "a stopped stream stays closed");
  assert.deepEqual(heard, [{ type: "job", job: { id: 1 } }]);
  assert.deepEqual(states, [true, false, false]);
});
