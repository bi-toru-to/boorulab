// An update can delete the older export files. That is off until chosen, a choice is
// remembered only when asked to be, and a remembered one can be changed for one update.
import { test } from "node:test";
import assert from "node:assert/strict";

class FakeElement {
  constructor(tag) { this.tag = tag; this.children = []; this.checked = false; }
  setAttribute() {}
  addEventListener() {}
  append(child) { this.children.push(child); }
  boxes() { return this.children.flatMap((c) => (c instanceof FakeElement ? (c.tag === "input" ? [c] : c.boxes()) : [])); }
}
FakeElement.prototype.classList = { add: () => {} };
globalThis.Node = FakeElement;
globalThis.document = {
  querySelector: () => null, documentElement: { lang: "en" },
  createElement: (tag) => new FakeElement(tag), createTextNode: (text) => text,
};

const { olderFilesChoice } = await import("../../boorulab/gui/static/js/sources.js");

function open(settings = {}) {
  const saved = [];
  const choice = olderFilesChoice({ settings, saveSettings: async (patch) => { saved.push(patch); } });
  const [older, remember] = choice.element.boxes();
  return { choice, older, remember, saved };
}

test("off until chosen, and a choice is for this update alone unless remembered", async () => {
  const { choice, older, remember, saved } = open();
  assert.deepEqual([older.checked, remember.checked, choice.chosen(), choice.kept], [false, false, false, false]);
  older.checked = true;
  await choice.keep();
  assert.equal(choice.chosen(), true);
  assert.deepEqual(saved, []);
});

test("remembered, either way", async () => {
  const on = open();
  on.older.checked = on.remember.checked = true;
  await on.choice.keep();
  assert.deepEqual(on.saved, [{ remove_older_exports: true }]);

  const off = open({ remove_older_exports: true });
  assert.deepEqual([off.older.checked, off.choice.chosen(), off.choice.kept], [true, true, true]);
  off.older.checked = false;
  await off.choice.keep();
  assert.deepEqual(off.saved, []); // for this update alone
  off.remember.checked = true;
  await off.choice.keep();
  assert.deepEqual(off.saved, [{ remove_older_exports: false }]);
});

test("nothing to choose where the export files stay as they are", () => {
  const { choice, older, remember } = open();
  choice.off(true);
  assert.deepEqual([older.disabled, remember.disabled], [true, true]);
  choice.off(false);
  assert.deepEqual([older.disabled, remember.disabled], [false, false]);
});
