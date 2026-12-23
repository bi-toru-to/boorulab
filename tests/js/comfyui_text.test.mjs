// The ComfyUI pack's text work: the word a suggestion replaces in a search and in a
// prompt, which boxes are prompts, a checked term's line, a job's row -- and the page
// script's own text, which must reach the page as written.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { isActive, isPrompt, jobView, problemLine, promptWord, replaceWord, searchWord }
  from "../../comfyui/web/boorulab_text.js";

test("a search's word is the term at the caret, after - or ~", () => {
  const value = "forest -nig ~lake";
  const word = searchWord(value, 11);
  assert.deepEqual([word.start, word.prefix, word.needle], [7, "-", "nig"]);
  assert.deepEqual(replaceWord(value, 11, word, "-night "), { value: "forest -night ~lake", caret: 14 });
  assert.equal(searchWord("~riv", 4).needle, "riv");
  assert.equal(searchWord("cat ", 4).needle, "");
});

test("taking a suggestion in the middle of a word replaces the whole word", () => {
  const value = "red_c*r blue";
  const word = searchWord(value, 5);
  assert.deepEqual(replaceWord(value, 5, word, "red_car "), { value: "red_car blue", caret: 8 });
});

test("a prompt's word is the tag between commas, its spaces read as underscores", () => {
  const value = "1girl, red ca, solo";
  const word = promptWord(value, 13);
  assert.deepEqual([word.start, word.needle], [7, "red_ca"]);
  assert.deepEqual(replaceWord(value, 13, word, "red car, "), { value: "1girl, red car, solo", caret: 16 });
  assert.equal(promptWord("(fore", 5).needle, "fore", "inside a weight's bracket");
  assert.equal(promptWord("a, <lora:sty", 12).needle, "", "a term with a colon is not a tag");
});

test("a box is a prompt by its node's output, its node's name or its own", () => {
  assert.ok(isPrompt({ outputs: [{ type: "CONDITIONING" }] }, { name: "anything" }));
  assert.ok(isPrompt({ comfyClass: "CLIPTextEncodeSDXL" }, { name: "x" }));
  assert.ok(isPrompt({ comfyClass: "Other" }, { name: "text_g" }));
  assert.ok(!isPrompt({ comfyClass: "MarkdownNote", outputs: [] }, { name: "note" }));
});

test("a checked term says its problem, what it means and what is close", () => {
  assert.equal(problemLine({ text: "forrest", problem: "alias", alias_of: "forest" }), "forrest: alias → forest");
  assert.equal(problemLine({ tag: "sparkly", problem: "unknown", suggestions: [{ name: "sparkle" }, "sparkles"] }),
    "sparkly: unknown (closest: sparkle, sparkles)");
});

test("a running job says how far it is; a finished one only its state", () => {
  const running = { state: "running", progress: { done: 1200, total: 4000, unit: "files", fraction: 0.3, detail: "e621" } };
  assert.deepEqual(jobView(running), { said: "1,200 of 4,000 files", fraction: 0.3, detail: "e621" });
  assert.deepEqual(jobView({ state: "queued", progress: null }), { said: "queued", fraction: null, detail: "" });
  assert.deepEqual(jobView({ state: "done", progress: { done: 5, total: 5, fraction: 1, detail: "x" } }),
    { said: "done", fraction: null, detail: "" });
  assert.equal(jobView({ state: "failed", error: { message: "no such database" } }).said, "failed: no such database");
  assert.equal(jobView({ state: "running", progress: { done: 9, total: 3, fraction: 3 } }).fraction, 1);
  assert.ok(isActive(running) && !isActive({ state: "cancelled" }));
});

test("the page script's texts keep their backslashes, and it styles nothing inline", () => {
  const source = readFileSync(new URL("../../comfyui/web/boorulab.js", import.meta.url), "utf8");
  // "\ " in a JavaScript string is a bare space: a backslash meant for the reader is "\\".
  assert.equal(source.match(/(?<!\\)\\ /g), null, "a lone backslash before a space is lost");
  assert.equal(source.match(/cssText/g), null, "looks belong in boorulab.css");
});
