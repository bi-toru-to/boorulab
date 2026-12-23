// Change the folder lists a batch's own folder, the collection's, and each other batch's.
// A batch saving into none of those -- kept in its old folder by a rename, or given one by
// hand -- sees that folder first and chosen, so keeping the dialog as it is moves nothing.
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.document = { querySelector: () => null };

const { setLocale } = await import("../../boorulab/gui/static/js/core/i18n.js");
const { folderChoices, whyNotRenamed } = await import("../../boorulab/gui/static/js/collections.js");
setLocale({ lang: "en" });

const values = ({ folders }) => folders.map(([value]) => value);

test("a batch kept in its old folder by a rename sees that folder, first and chosen", () => {
  const got = folderChoices({ boats: {}, night2: { dest: "night" } }, "night2");
  assert.equal(got.current, "night");
  assert.deepEqual(got.folders, [
    ["night", "Its current folder (night)"],
    ["", "Its own (night2)"],
    [".", "The collection's folder itself"],
    ["boats", "Shared with boats (boats)"],
  ]);
});

test("a folder written by hand is offered as it is", () => {
  const got = folderChoices({ a: { dest: "sets/inner" } }, "a");
  assert.equal(got.current, "sets/inner");
  assert.deepEqual(values(got), ["sets/inner", "", "."]);
});

test("a batch in one of the usual folders gets no extra choice", () => {
  const batches = { a: {}, b: { dest: "a" }, c: { dest: "." }, d: { dest: "d" } };
  assert.deepEqual(folderChoices(batches, "a"), {
    current: "",
    folders: [["", "Its own (a)"], [".", "Shared with c (.)"],
      ["a", "Shared with b (a)"], ["d", "Shared with d (d)"]],
  });
  assert.equal(folderChoices(batches, "b").current, "a");
  assert.deepEqual(values(folderChoices(batches, "b")), ["", ".", "a", "d"]);
  assert.equal(folderChoices(batches, "c").current, ".");
  assert.deepEqual(values(folderChoices(batches, "c")), ["", ".", "a", "d"]);
  // A folder set to the batch's own name is its own folder: offered once.
  assert.equal(folderChoices(batches, "d").current, "");
  assert.deepEqual(values(folderChoices(batches, "d")), ["", ".", "a"]);
});

test("a folder another batch shares is chosen under that batch's name, not twice", () => {
  const got = folderChoices({ peaks: { dest: "old" }, lakes: { dest: "old" } }, "lakes");
  assert.equal(got.current, "old");
  assert.deepEqual(values(got), ["", ".", "old"]);
});

test("a batch can't be renamed while a job works in its collection's folder", () => {
  const folder = "D:\\boorus\\e621\\downloads\\forest";
  const job = (more) => ({ id: 1, operation: "profile_run", state: "running", folder, ...more });
  assert.match(whyNotRenamed([job()], folder), /Rename the batch once it has finished/);
  assert.ok(whyNotRenamed([job({ state: "queued" })], folder)); // waiting its turn
  assert.ok(whyNotRenamed([job({ folder: "d:/boorus/e621/downloads/forest/" })], folder));
  for (const state of ["done", "failed", "cancelled"]) assert.equal(whyNotRenamed([job({ state })], folder), null);
  assert.equal(whyNotRenamed([job({ folder: "D:/boorus/e621/downloads/other" })], folder), null);
  assert.equal(whyNotRenamed([job({ folder: null })], folder), null);
  assert.equal(whyNotRenamed([job({ operation: "database_build" })], folder), null);
  assert.equal(whyNotRenamed(undefined, folder), null);
  assert.equal(whyNotRenamed([job()], ""), null);
});
