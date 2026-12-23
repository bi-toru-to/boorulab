// The forms the dialogs share: renames read from and written back to the text typed,
// and what a schema says about a step's settings -- its kinds, what it starts with,
// what counts as set, and the line that sums it up.

import { test } from "node:test";
import assert from "node:assert/strict";

import { emptyOf, formatPairs, isSet, kindOf, labelOf, parsePairs, startingValues, summarize, words }
  from "../../boorulab/gui/static/js/core/form.js";

test("renames are read as tag=written as, separated by commas", () => {
  assert.deepEqual(parsePairs("red_car = car, feline=big cat"), { red_car: "car", feline: "big cat" });
});

test("a rename without both sides is left out", () => {
  assert.deepEqual(parsePairs("lonely, =nothing, nothing=, ok=fine"), { ok: "fine" });
  assert.deepEqual(parsePairs(""), {});
});

test("renames are written back as they are read", () => {
  assert.equal(formatPairs({ red_car: "car", feline: "cat" }), "red_car=car, feline=cat");
  assert.deepEqual(parsePairs(formatPairs({ red_car: "car", feline: "cat" })), { red_car: "car", feline: "cat" });
  assert.equal(formatPairs(undefined), "");
});

// As the library's tag op rows give them (tagfiles.tag_op_rows).
const CATEGORY = { anyOf: [{ type: "array", items: { type: "string" } }, { type: "string" }, { type: "null" }],
  default: null, "x-choices-from": "site.tag_categories" };
const PREFIX = { properties: { text: { type: "string" }, category: CATEGORY, labels: { type: "boolean", default: false } },
  required: ["text"] };

test("a schema property's kind reads through null and one-or-several", () => {
  assert.deepEqual(kindOf(CATEGORY), { type: "array", choices: null, nullable: true, categories: true,
    itemChoices: null, labels: {} });
  // A list of fixed values is ticked, each by its words where the schema gives them.
  const tools = { type: "array", items: { enum: ["a_tool", "b_tool"], type: "string" },
    "x-choice-labels": { a_tool: "Tool A" } };
  assert.deepEqual(kindOf(tools).itemChoices, ["a_tool", "b_tool"]);
  assert.equal(kindOf(tools).labels.a_tool, "Tool A");
  assert.equal(kindOf({ type: "object", additionalProperties: { type: "string" } }).type, "pairs");
  assert.equal(kindOf({ enum: ["none", "comfyui"], type: "string" }).type, "choice");
  assert.equal(emptyOf({ type: "integer" }), 1);
  assert.equal(emptyOf(CATEGORY), null);
});

test("a new step starts with what it requires, a category from the site", () => {
  assert.deepEqual(startingValues(PREFIX), { text: "" });
  const setCategory = { properties: { names: { type: "array" }, category: { type: "string", "x-choices-from": "site.tag_categories" } },
    required: ["names", "category"] };
  assert.deepEqual(startingValues(setCategory, ["artist", "general"]), { names: [], category: "artist" });
});

test("only what differs from the default is set, and the summary says it", () => {
  assert.equal(isSet({ type: "boolean", default: true }, true), false);
  assert.equal(isSet({ type: "boolean", default: true }, false), true);
  assert.equal(isSet({ type: "boolean", default: true }, undefined), false);
  assert.equal(summarize(PREFIX, { text: "by ", category: ["artist"], labels: false }), "text “by ”; category artist");
  assert.equal(summarize(PREFIX, { text: "@", labels: true }), "text “@”; labels");
  assert.equal(words("keep_first"), "Keep first");
});

test("a setting is labelled by its own title, else by its name in words", () => {
  // pydantic makes up "Remove Tags" for remove_tags; only a title given says more.
  assert.equal(labelOf("remove_tags", { title: "Remove Tags" }), "Remove tags");
  assert.equal(labelOf("crf", { title: "Quality (CRF)" }), "Quality (CRF)");
  assert.equal(labelOf("names", {}), "Names");
  const schema = { properties: { crf: { title: "Quality (CRF)", type: "integer", default: 30 } } };
  assert.equal(summarize(schema, { crf: 24 }), "quality (crf) 24");
  // A choice by its words, where the schema has them.
  const tools = { properties: { files: { type: "array", items: { enum: ["a_b", "c"] }, default: [],
    "x-choice-labels": { a_b: "A to B" } }, kind: { enum: ["x"], "x-choice-labels": { x: "Ex" } } } };
  assert.equal(summarize(tools, { files: ["a_b", "c"], kind: "x" }), "files A to B, c; kind “Ex”");
  // A tag or a text that is also the name of something every object has.
  const drop = { properties: { names: { type: "array" }, text: { type: "string" } } };
  assert.equal(summarize(drop, { names: ["constructor", "red_car"], text: "toString" }),
    "names constructor, red_car; text “toString”");
});
