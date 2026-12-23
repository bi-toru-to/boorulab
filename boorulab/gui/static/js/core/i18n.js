// The app's words in the user's language.
//
//   t("Save posts…")                          -> "投稿を保存…"
//   t("Saved the search as “{name}”.", { name })
//   tn("{n} post", "{n} posts", n)            -> by the language's plural rules
//   t("[layout] Save")                        -> a context tells two meanings apart; never shown
//
// The texts come from the server's `locale` operation at boot: the language chosen in
// Settings, or the browser's. A text not translated shows in English. Write the English
// as a literal in the call -- `boorulab locale update` finds them there -- and pass what
// changes as {placeholders}, never by joining strings. The same calls are on the app
// (app.t, app.tn) for extensions, whose own texts their locales/ folder translates.
// `?lang=qps` shows every text as ⟦Šåvé…⟧, longer than English: anything still plain is
// a text not yet passed through t().

let lang = "en";
let strings = {};
let rules = new Intl.PluralRules("en");
const englishRules = new Intl.PluralRules("en");

const CONTEXT = /^\[[^\]\n]{1,40}\] /;
const PLACEHOLDER = /\{(\w+)\}/g;
const PSEUDO = "qps";
const ACCENTS = { a: "å", c: "ç", e: "é", i: "î", n: "ñ", o: "ö", s: "š", u: "û", y: "ý", z: "ž",
  A: "Å", C: "Ç", E: "É", I: "Î", N: "Ñ", O: "Ö", S: "Š", U: "Û", Y: "Ý", Z: "Ž" };

/** Use a language: {lang, strings} as the `locale` operation answers. */
export function setLocale(locale = {}) {
  lang = locale.lang || "en";
  strings = locale.strings || {};
  try { rules = new Intl.PluralRules(lang === PSEUDO ? "en" : lang); } catch { rules = englishRules; }
}

/** The language in use, for Intl formatting: "en", "ja", "zh-Hans", … */
export function currentLang() { return lang === PSEUDO ? "en" : lang; }

/** A text as English shows it: without its [context]. */
export const display = (key) => key.replace(CONTEXT, "");

function fill(text, params) {
  if (!params) return text;
  return text.replace(PLACEHOLDER, (whole, name) => (name in params ? String(params[name]) : whole));
}

/** `text` in the made-up language: accented, a third longer, in ⟦⟧; placeholders kept. */
export function pseudo(text) {
  const out = text.split(/(\{\w+\})/).map((part) => (/^\{\w+\}$/.test(part)
    ? part : part.replace(/[a-zA-Z]/g, (c) => ACCENTS[c] || c))).join("");
  return `⟦${out}${"·".repeat(Math.floor(text.length / 3))}⟧`;
}

/** Marks a text kept in a constant made before the language is known (a module's
 * table of labels): it is found for translation, and t() translates it where shown. */
export const N_ = (text) => text;

/** `text` in the user's language, its {placeholders} filled from `params`. */
export function t(text, params) {
  if (!text) return text;
  if (lang === PSEUDO) return fill(pseudo(display(text)), params);
  const found = strings[text];
  const value = typeof found === "string" ? found
    : found && typeof found === "object" ? found.other || Object.values(found)[0] : display(text);
  return fill(value, params);
}

/** A text with a count: `one` and `other` in English (`other` is its key), by `n`;
 * {n} shows the count as the language writes numbers (5,937,820). */
export function tn(one, other, n, params) {
  let shown = n;
  try { shown = typeof n === "number" ? new Intl.NumberFormat(currentLang()).format(n) : n; } catch { /* as it is */ }
  const all = { ...params, n: shown };
  if (lang === PSEUDO) return fill(pseudo(display(englishRules.select(n) === "one" ? one : other)), all);
  const found = strings[other];
  if (found === undefined) return fill(display(englishRules.select(n) === "one" ? one : other), all);
  if (typeof found === "string") return fill(found, all);
  return fill(found[rules.select(n)] || found.other || Object.values(found)[0], all);
}
