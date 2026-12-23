// Settings > Extensions > Check for newer versions: the answer above the list. "None has a
// newer version out" is only said of extensions whose releases were read; one that couldn't
// be checked -- GitHub out of reach, switched off, not loaded -- is named as not checked.
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.document = { querySelector: () => null };

const { setLocale } = await import("../../boorulab/gui/static/js/core/i18n.js");
const { checkSummary } = await import("../../boorulab/gui/static/js/dialogs.js");
setLocale({ lang: "en" });

const row = (name, status) => ({ name, status, newer: status === "newer" });

test("all read, none newer", () => {
  assert.equal(checkSummary([row("A", "current"), row("B", "unreleased")]), "None has a newer version out.");
});

test("some newer, all read", () => {
  assert.equal(checkSummary([row("A", "newer"), row("B", "current"), row("C", "newer")]),
    "A newer version is out of: A, C. Install it as you installed the one you have.");
});

test("GitHub out of reach: nothing is said of what is out", () => {
  assert.equal(checkSummary([row("A", "error"), row("B", "error")]), "None could be checked: each says why below.");
});

test("some read and some not: the rest are named", () => {
  for (const status of ["error", "off", "not_loaded", "no_repository", "unsupported", "unreadable"]) {
    assert.equal(checkSummary([row("A", "current"), row("B", status)]),
      "None of those checked has a newer version out. Not checked: B.", status);
  }
  assert.equal(checkSummary([row("A", "newer"), row("B", "error")]),
    "A newer version is out of: A. Install it as you installed the one you have. Not checked: B.");
});
