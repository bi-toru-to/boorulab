// The Save panel's button says what its plan counted only while that plan is on screen: a
// change of the choices or of the search takes the count away with the plan.
import { test } from "node:test";
import assert from "node:assert/strict";

class FakeElement {
  constructor(tag) {
    Object.assign(this, { tag, attrs: {}, kids: [], listeners: {}, dataset: {}, style: {}, value: "",
      className: "", disabled: false, hidden: false, isConnected: true });
    const classes = new Set();
    this.classList = { add: (c) => classes.add(c), remove: (c) => classes.delete(c),
      toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)), contains: (c) => classes.has(c) };
  }
  get firstChild() { return this.kids[0] ?? null; }
  get textContent() { return this.kids.map((k) => (k instanceof FakeElement ? k.textContent : k.text)).join(""); }
  set textContent(text) { this.kids = text ? [{ text: String(text), remove: () => this.kids.shift() }] : []; }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  append(...nodes) {
    for (const node of nodes) { node.parent = this; this.kids.push(node); }
  }
  remove() { this.parent.kids.splice(this.parent.kids.indexOf(this), 1); }
  /** Only a field's own row is asked for here, to give it a tooltip. */
  closest() { return new FakeElement("div"); }
  querySelector() { return new FakeElement("label"); }
  querySelectorAll() { return []; }
  all() { return this.kids.flatMap((k) => (k instanceof FakeElement ? [k, ...k.all()] : [])); }
  fire(name, event = {}) { return Promise.all((this.listeners[name] || []).map((fn) => fn(event))); }
}
globalThis.Node = FakeElement;
globalThis.document = {
  querySelector: () => null,
  documentElement: { lang: "en" },
  createElement: (tag) => new FakeElement(tag),
  createTextNode: (text) => { const node = new FakeElement("#text"); node.textContent = text; return node; },
};

const { saveForm } = await import("../../boorulab/gui/static/js/workbench/save.js");
const { Store } = await import("../../boorulab/gui/static/js/core/store.js");

const PLAN = { posts: 7, bytes: 10, output_dir: "C:/saved", stages: [], diagnostics: [], examples: [], batches: [{}] };

function panel() {
  const store = new Store({ db: "a", query: {}, count: 7, revision: 1, picked: new Set(), settings: {} });
  const calls = [];
  const app = { store, settings: {}, qc: { settled: Promise.resolve(), multi: false, pickedNames: () => [...store.get("picked")].map(String) },
    saveSettings: async () => {}, emit() {}, toast() {},
    api: { op: async (name, args) => { calls.push({ name, args }); return { ...PLAN }; } } };
  const form = saveForm(app);
  const buttons = form.all().filter((el) => el.tag === "button");
  const go = buttons.find((el) => el.attrs.type === "submit");
  const check = buttons[buttons.indexOf(go) - 1];
  const plan = form.all().find((el) => el.attrs["aria-live"] === "polite");
  return { app, store, calls, form, go, check, plan };
}

const settle = () => new Promise((resolve) => { setTimeout(resolve, 5); });

for (const [what, change] of [
  ["a choice", ({ form }) => form.all().find((el) => el.attrs.type === "checkbox").fire("change")],
  ["the posts picked", ({ store }) => store.set({ picked: new Set([1, 2]) })],
  ["the search", ({ store }) => store.set({ revision: 2 })],
  ["the dialog's choices", ({ app, store }) => {
    app.settings = { save_folder: "elsewhere" };
    store.set({ settings: app.settings });
  }],
]) {
  test(`the button's count goes with the plan when ${what} changes`, async () => {
    const it = panel();
    await it.check.fire("click");
    assert.equal(it.go.textContent, "Save 7 posts");
    assert.equal(it.go.disabled, false);
    assert.ok(it.plan.firstChild);
    await change(it);
    await settle();
    assert.deepEqual([it.go.textContent, it.go.disabled, it.plan.firstChild], ["Save", true, null]);
  });
}

for (const [what, change] of [
  ["the search changes", ({ store }) => store.set({ revision: 2 })],
  ["the posts picked change", ({ store }) => store.set({ picked: new Set([1, 2]) })],
]) test(`a plan on its way when ${what} is made again, of the new posts`, async () => {
  const it = panel();
  const answers = [];
  it.app.api.op = () => new Promise((resolve) => { answers.push(resolve); });
  const asked = it.check.fire("click");
  await settle();
  change(it);
  await settle();
  answers[0]({ ...PLAN }); // the old posts'
  await asked;
  assert.deepEqual([it.go.textContent, it.go.disabled, it.plan.firstChild], ["Save", true, null]);
  answers[1]({ ...PLAN, posts: 4 });
  await settle();
  assert.deepEqual([it.go.textContent, it.go.disabled, answers.length], ["Save 4 posts", false, 2]);
});

test("a plan on its way when a choice changes is dropped", async () => {
  const it = panel();
  const answers = [];
  it.app.api.op = () => new Promise((resolve) => { answers.push(resolve); });
  const asked = it.check.fire("click");
  await settle();
  it.form.all().find((el) => el.attrs.type === "checkbox").fire("change");
  await settle();
  answers[0]({ ...PLAN });
  await asked;
  assert.deepEqual([it.go.textContent, it.go.disabled, it.plan.firstChild, answers.length], ["Save", true, null, 1]);
});

for (const [what, plan, says] of [
  ["no size", { posts: 7, bytes: 0, unsized: 7 }, ["7 posts, of unknown size.", "The site doesn't give file sizes"]],
  ["some sizes", { posts: 7, bytes: 2_000_000, unsized: 3 }, ["7 posts, up to 2 MB for those with a known size.", "gives no size for 3 of them"]],
  ["every size", { posts: 7, bytes: 2_000_000, unsized: 0 }, ["7 posts, up to 2 MB."]],
  ["no size, some saved before", { posts: 7, bytes: 0, unsized: 7, batches: [{ already_obtained: 2 }] },
    ["7 posts, of unknown size, leaving out 2 saved here before."]],
]) {
  test(`a plan says what it knows of its size when the site gives ${what}`, async () => {
    const it = panel();
    it.app.api.op = async () => ({ ...PLAN, ...plan });
    await it.check.fire("click");
    for (const words of says) assert.ok(it.plan.textContent.includes(words), it.plan.textContent);
    assert.ok(!it.plan.textContent.includes("0 B"));
  });
}

test("Stats says what it knows of the size", async () => {
  const { partSized } = await import("../../boorulab/gui/static/js/workbench/plan_size.js");
  assert.equal(partSized({ posts: 7, bytes: 0, unsized: 7 }), "7 posts, of unknown size.");
  assert.equal(partSized({ posts: 7, bytes: 2_000_000, unsized: 3 }), "7 posts, 2 MB for those with a known size.");
});
