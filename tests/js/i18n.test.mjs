// The app's texts in the user's language: keyed by their English, filled from
// placeholders, plurals by the language's rules, English where a text is missing, and
// the made-up language that shows what was left out.
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.document = { querySelector: () => null };

const { setLocale, t, tn, pseudo, display, currentLang } = await import("../../boorulab/gui/static/js/core/i18n.js");
const { num, short, bytes } = await import("../../boorulab/gui/static/js/core/dom.js");

test("English: the text itself, its context left out, its placeholders filled", () => {
  setLocale({ lang: "en" });
  assert.equal(t("Save posts…"), "Save posts…");
  assert.equal(t("[layout] Save"), "Save");
  assert.equal(t("Saved the search as “{name}”.", { name: "forest" }), "Saved the search as “forest”.");
  assert.equal(t("{missing} stays"), "{missing} stays");
  assert.equal(tn("{n} post", "{n} posts", 1), "1 post");
  assert.equal(tn("{n} post", "{n} posts", 4), "4 posts");
  assert.equal(display("[menu] File"), "File");
});

test("another language: its texts, plural forms by its rules, English for the rest", () => {
  setLocale({ lang: "ru", strings: {
    "Save posts…": "Сохранить посты…",
    "{n} posts": { one: "{n} пост", few: "{n} поста", many: "{n} постов", other: "{n} поста" },
    "[layout] Save": "Сохранение",
  } });
  assert.equal(currentLang(), "ru");
  assert.equal(t("Save posts…"), "Сохранить посты…");
  assert.equal(t("[layout] Save"), "Сохранение");
  assert.equal(t("Cancel"), "Cancel");
  assert.deepEqual([1, 3, 5, 21].map((n) => tn("{n} post", "{n} posts", n)),
    ["1 пост", "3 поста", "5 постов", "21 пост"]);
  assert.equal(tn("{n} file", "{n} files", 2), "2 files");
  setLocale({ lang: "ja", strings: { "{n} posts": { other: "{n} 件の投稿" } } });
  assert.equal(tn("{n} post", "{n} posts", 1), "1 件の投稿");
});

test("numbers follow the language", () => {
  setLocale({ lang: "en" });
  assert.equal(num(5937820), "5,937,820");
  assert.equal(short(5937820), "5.9 M");
  assert.equal(bytes(1400000000), "1.4 GB");
  setLocale({ lang: "ru" });
  assert.equal(bytes(1400000000), "1,4 GB");
  assert.match(short(5937820), /5,9\s?млн/);
  setLocale({ lang: "ja" });
  assert.equal(short(5937820), "593.8万");
  setLocale({ lang: "en" });
});

test("the made-up language marks every text, keeps placeholders and the plural", () => {
  assert.equal(pseudo("Save {n}"), "⟦Šåvé {n}··⟧");
  setLocale({ lang: "qps" });
  assert.equal(t("Cancel"), "⟦Çåñçél··⟧");
  assert.equal(tn("{n} post", "{n} posts", 1), "⟦1 pöšt··⟧");
  assert.equal(currentLang(), "en");
  setLocale({ lang: "en" });
});
