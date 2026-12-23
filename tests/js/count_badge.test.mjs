// The count in the top bar, with several sites: the count Stats and the Funnel give, also
// when the sites select too many to compare picture by picture.
import { test } from "node:test";
import assert from "node:assert/strict";

class FakeElement {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.attrs = {};
    this.children = [];
    this.dataset = {};
    this.style = { setProperty: () => {} };
    this.classes = new Set();
    this.classList = { add: () => {}, remove: () => {},
      toggle: (name, on) => { if (on) this.classes.add(name); else this.classes.delete(name); } };
    this.textContent = "";
  }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  getAttribute(name) { return this.attrs[name] ?? null; }
  addEventListener() {}
  append(child) { this.children.push(child); }
}
globalThis.Node = FakeElement;
globalThis.ResizeObserver = class { observe() {} disconnect() {} };
globalThis.document = {
  documentElement: { lang: "en" },
  querySelector: () => null,
  createElement: (tag) => new FakeElement(tag),
  createTextNode: (text) => text,
  addEventListener: () => {},
  removeEventListener: () => {},
};

const { countBadge, searchNotes } = await import("../../boorulab/gui/static/js/workbench/funnel.js");

function badge(state) {
  const app = { store: { state: { idle: false, counting: false, error: null, db: "e621", ...state }, on: () => {} } };
  return countBadge(app);
}

const sites = (combined) => ({
  sites: [{ db: "e621", count: 392537, notes: [] }, { db: "danbooru", count: 0, notes: [] }],
  combined,
});

test("too many to compare: the sites' counts added up, and the tip says so", () => {
  // Stats and the Funnel give 392,537 here: so must the top bar.
  const el = badge({ alsoDbs: ["danbooru"], siteCounts: sites(null), count: 392537 });
  assert.equal(el.textContent, "392,537 on 2 databases");
  assert.match(el.dataset.tip, /^e621: 392,537 · danbooru: 0\. Too many posts to compare the sites by image/);
});

test("compared: the distinct pictures, and each site's count in the tip", () => {
  const el = badge({ alsoDbs: ["danbooru"], siteCounts: { ...sites(5013), sites: [
    { db: "e621", count: 3013, notes: [] }, { db: "danbooru", count: 2000, notes: [] }] }, count: 5013 });
  assert.equal(el.textContent, "5,013 on 2 databases");
  assert.equal(el.dataset.tip, "e621: 3,013 · danbooru: 2,000");
});

// A search's notes (an old name, a rare tag's slip) were kept by the workbench and shown
// nowhere (the review of 2026-12-16): the Funnel and the empty results list them, and the
// count marks them, its tip saying them, for a layout without the Funnel.
const slip = { kind: "tag_slip", severity: "info",
  message: "'sitting_on_the_ground' is a tag on 1 post; 'sitting_on_ground' (11,771) may be what was meant" };
const conflict = { kind: "tag_conflict", severity: "warning", message: "an exclusion gave way" };

test("a search's notes mark the count and are in its tip", () => {
  const el = badge({ count: 0, total: 6075380, diagnostics: [slip] });
  assert.ok(el.classes.has("has-notes") && !el.classes.has("has-warning"));
  assert.ok(el.dataset.tip.endsWith(` · ${slip.message}`));
  assert.ok(badge({ count: 3, total: 9, diagnostics: [slip, conflict] }).classes.has("has-warning"));
});

test("no mark without notes, while counting, or for several databases", () => {
  assert.ok(!badge({ count: 3, total: 9, diagnostics: [] }).classes.has("has-notes"));
  assert.ok(!badge({ counting: true, count: 3, total: 9, diagnostics: [slip] }).classes.has("has-notes"));
  const several = badge({ alsoDbs: ["danbooru"], siteCounts: sites(5), count: 5, diagnostics: [slip] });
  assert.ok(!several.classes.has("has-notes"));
});

test("the notes are a list, each with its severity", () => {
  assert.equal(searchNotes([]), null);
  assert.equal(searchNotes(undefined), null);
  const list = searchNotes([slip, conflict]);
  assert.deepEqual(list.children.map((li) => li.attrs["data-severity"]), ["info", "warn"]);
});
