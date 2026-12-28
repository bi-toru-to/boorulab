// Stats says what it knows of the posts' size: a site that gives none isn't said to store 0 B.
import { test } from "node:test";
import assert from "node:assert/strict";

class FakeElement {
  constructor(tag) {
    Object.assign(this, { tag, attrs: {}, kids: [], dataset: {}, style: { setProperty() {} }, isConnected: true });
    this.classList = { add() {}, remove() {}, toggle() {}, contains: () => false };
  }
  get firstChild() { return this.kids[0] ?? null; }
  get textContent() { return this.kids.map((k) => (k instanceof FakeElement ? k.textContent : String(k))).join(""); }
  set textContent(text) { this.kids = [text]; }
  setAttribute(name, value) { this.attrs[name] = value; }
  removeAttribute(name) { delete this.attrs[name]; }
  addEventListener() {}
  append(...nodes) { this.kids.push(...nodes); }
  replaceChildren(...nodes) { this.kids = nodes; }
  removeChild(node) { this.kids.splice(this.kids.indexOf(node), 1); }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  closest() { return null; }
}
globalThis.Node = FakeElement;
globalThis.window = { addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) };
globalThis.document = { documentElement: { lang: "en" }, querySelector: () => null, addEventListener() {},
  createElement: (tag) => new FakeElement(tag), createTextNode: (text) => text };

const { statsView } = await import("../../boorulab/gui/static/js/workbench/views.js");
const { Store } = await import("../../boorulab/gui/static/js/core/store.js");

for (const [size, says] of [
  [{ bytes: 2_000_000, unsized: 0 }, "7 posts, 2 MB as the site stores them."],
  [{ bytes: 2_000_000, unsized: 3 }, "7 posts, 2 MB for those with a known size."],
  [{ bytes: 0, unsized: 7 }, "7 posts, of unknown size."],
]) {
  test(`Stats: ${says}`, async () => {
    const box = new FakeElement("div");
    const stats = { posts: 7, ratings: [], media: [], ext: [], years: [], score: [], ...size };
    const store = new Store({ db: "a", query: {}, count: 7, revision: 1, view: "stats", idle: false });
    const app = { store, settings: {}, qc: { settled: Promise.resolve(), multi: false, sitesArgs: {} },
      memo: async () => stats, on() {}, toast(text) { throw new Error(text); } };
    statsView(box, app);
    await new Promise((resolve) => { setTimeout(resolve, 20); });
    assert.ok(box.textContent.startsWith(says), box.textContent);
  });
}
