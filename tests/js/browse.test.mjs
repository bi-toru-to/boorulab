// A Browse… button asks the server for the system's own dialog. While the dialog is open
// the button closes it: one that opened behind other windows kept the page waiting.
import { test } from "node:test";
import assert from "node:assert/strict";

class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.attrs = {};
    this.children = [];
    this.listeners = {};
    this.dataset = {};
    this.classList = { add: () => {} };
  }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  append(child) { this.children.push(child); }
  click() { return Promise.all((this.listeners.click || []).map((fn) => fn())); }
}
globalThis.Node = FakeElement;
globalThis.document = {
  querySelector: () => null,
  documentElement: { lang: "en" },
  createElement: (tag) => new FakeElement(tag),
  createTextNode: (text) => text,
};

const { browseButton } = await import("../../boorulab/gui/static/js/core/form.js");

/** An app whose dialog stays open until answered, or until pick_close closes it. */
function fakeApp() {
  const calls = [];
  let answer = () => {};
  const app = {
    calls,
    toast: (message) => calls.push(["toast", message]),
    api: {
      op: (name, payload) => {
        calls.push([name, payload]);
        if (name === "pick_close") { answer({ path: null }); return Promise.resolve({ closed: true }); }
        return new Promise((resolve) => { answer = resolve; });
      },
    },
  };
  return { app, answerWith: (path) => answer({ path }) };
}

test("while the dialog is open, the button closes it", async () => {
  const { app } = fakeApp();
  const chosen = [];
  const button = browseButton(app, { folder: true, title: "Folder", tip: "Choose", onPath: (p) => chosen.push(p) });
  const asking = button.click();
  assert.deepEqual(app.calls, [["pick_folder", { title: "Folder" }]]);
  assert.equal(button.textContent, "Close the dialog");
  assert.match(button.attrs["data-tip"], /perhaps behind other windows/);
  await button.click(); // closes the open one; asks for no second dialog
  await asking;
  assert.deepEqual(app.calls.map(([name]) => name), ["pick_folder", "pick_close"]);
  assert.deepEqual(chosen, []);
  assert.equal(button.textContent, "Browse…");
  assert.equal(button.attrs["data-tip"], "Choose");
});

test("a path chosen is handed on, and the button is Browse… again", async () => {
  const { app, answerWith } = fakeApp();
  const chosen = [];
  const button = browseButton(app, { title: "File", tip: "Choose", onPath: (p) => chosen.push(p) });
  const asking = button.click();
  assert.equal(app.calls[0][0], "pick_file");
  answerWith("C:/data/ids.txt");
  await asking;
  assert.deepEqual(chosen, ["C:/data/ids.txt"]);
  assert.equal(button.textContent, "Browse…");
});
