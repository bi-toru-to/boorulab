// The Filters panel's controls: a nested query shown as the criteria text a command
// line takes, and a grouped membership value said rather than squeezed into one box.

import { test } from "node:test";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";

import { criteriaText } from "../../boorulab/gui/static/js/core/widgets.js";

test("a pool query reads as criteria text, not [object Object]", () => {
  assert.equal(criteriaText({ min_post_count: 10 }), "min_post_count=10");
  assert.equal(criteriaText({ categories: ["series"], min_post_count: 10 }), "categories=series; min_post_count=10");
  assert.equal(criteriaText({ at_least: 0.9, query: { ratings: ["safe"] } }), "at_least=0.9; ratings=safe");
  assert.equal(criteriaText("categories=series"), "categories=series");
  assert.equal(criteriaText(null), "");
});

test("every pool criterion is written as the library writes it", () => {
  // The same cases tests/test_options.py reads back through the library.
  const cases = JSON.parse(readFileSync(new URL("./criteria_cases.json", import.meta.url), "utf-8"));
  for (const { value, text } of cases) assert.equal(criteriaText(value), text);
});
