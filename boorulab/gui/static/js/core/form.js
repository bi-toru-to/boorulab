// Form controls the dialogs share, and fields made from a JSON Schema -- a tag-file
// step's settings, or an option an earlier save set -- so a setting the library (or an
// extension) adds gets a control with no edit here. "More" sections keep a dialog to
// its essentials: closed, unless something inside is set.

import { h, fill } from "./dom.js";

import { t } from "./i18n.js";
// ----------------------------------------------------------------- values as text

/** "red_car=car, feline=cat" as {red_car: "car", feline: "cat"}; a pair missing a side is left out. */
export function parsePairs(text) {
  const out = {};
  for (const part of (text || "").split(",")) {
    const at = part.indexOf("=");
    const [from, to] = [part.slice(0, at).trim(), part.slice(at + 1).trim()];
    if (at > 0 && from && to) out[from] = to;
  }
  return out;
}

export const formatPairs = (pairs) => Object.entries(pairs || {}).map(([from, to]) => `${from}=${to}`).join(", ");

/** "keep_first" as "Keep first". */
export const words = (name) => (name.charAt(0).toUpperCase() + name.slice(1)).replace(/_/g, " ");

// ------------------------------------------------------------------ schema reading

/** A property's kind, with `anyOf: [X, null]` read as an X that may be left empty and a
 * choice of one-or-several (a category, or a list of them) read as the list. */
export function kindOf(prop) {
  const options = prop.anyOf || [prop];
  const kinds = options.filter((o) => o.type !== "null");
  const one = kinds.find((o) => o.type === "array") || kinds[0] || {};
  const type = one.type === "object" ? "pairs" : one.enum || prop.enum ? "choice" : one.type || "string";
  return { type, choices: one.enum || prop.enum || null, nullable: kinds.length < options.length,
    // A list of fixed values -- tuple[Literal[...], ...] -- is ticked, not typed.
    itemChoices: type === "array" ? one.items?.enum || null : null,
    // Words for the values, where the schema gives them (x-choice-labels).
    labels: prop["x-choice-labels"] || one["x-choice-labels"] || {},
    categories: prop["x-choices-from"] === "site.tag_categories" };
}

/** What a property is when nothing is given: its default, else the empty value of its kind. */
export function emptyOf(prop) {
  if ("default" in prop) return prop.default;
  const { type, nullable, choices } = kindOf(prop);
  if (nullable) return null;
  return { boolean: false, integer: 1, number: 1, array: [], pairs: {}, choice: choices?.[0] }[type] ?? "";
}

const same = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/** Whether ``value`` says something its property's default does not. */
export const isSet = (prop, value) => value !== undefined && !same(value, "default" in prop ? prop.default : undefined);

/** A new value for every property of a schema: what a step starts with. */
export function startingValues(schema, categories = []) {
  const out = {};
  for (const [key, prop] of Object.entries(schema.properties || {})) {
    if (!(schema.required || []).includes(key)) continue;
    const { categories: fromSite, type } = kindOf(prop);
    out[key] = fromSite && type !== "array" ? (categories[0] ?? "") : emptyOf(prop);
  }
  return out;
}

/** A value in words, where the schema has them. Its own words only: a tag may be called
 * "constructor", which every object has. */
const wordsFor = (labels, value) => (Object.hasOwn(labels, value) ? labels[value] : value);

/** One line for a step's settings: what is set, in words. */
export function summarize(schema, values) {
  const shown = (v, labels) => (Array.isArray(v) ? v.map((x) => wordsFor(labels, x)).join(", ")
    : v && typeof v === "object" ? formatPairs(v)
      : typeof v === "string" ? `“${wordsFor(labels, v)}”` : String(v));
  return Object.entries(schema.properties || {})
    .filter(([key, prop]) => isSet(prop, values[key]) && !same(values[key], []) && !same(values[key], {}))
    .map(([key, prop]) => {
      const label = labelOf(key, prop).toLowerCase();
      return values[key] === true ? label : `${label} ${shown(values[key], kindOf(prop).labels)}`;
    })
    .join("; ");
}

// --------------------------------------------------------------------- controls

/** The library's description of a save option (``group`` is tag_files, images, reports
 * or download), for its tooltip. */
export function optionHelp(app, group, field) {
  return app.catalog?.save_options?.[group]?.properties?.[field]?.description || "";
}

export function select(label, choices, value, onChange, tip) {
  const el = h("select.select", { "aria-label": label },
    choices.map(([v, text]) => h("option", { value: v, selected: v === value }, text)));
  el.addEventListener("change", () => onChange(el.value));
  return h("div.field", h("label.field-label", { "data-tip": tip }, label), el);
}

export function check(label, value, onChange, tip) {
  const box = h("input", { type: "checkbox", checked: !!value });
  box.addEventListener("change", () => onChange(box.checked));
  return h("label.check", { "data-tip": tip }, box, ` ${label}`);
}

/** Values typed with commas between them. */
export function listField(label, values, onChange, { placeholder = "", tip } = {}) {
  const input = h("input.input", { value: (values || []).join(", "), placeholder, "aria-label": label, spellcheck: false });
  input.addEventListener("change", () => onChange(input.value.split(",").map((x) => x.trim()).filter(Boolean)));
  return h("div.field", h("label.field-label", { "data-tip": tip }, label), input);
}

/** Pairs typed as "tag=written as", with commas between them. */
export function pairsField(label, pairs, onChange, { placeholder = "red_car=car, feline=cat", tip } = {}) { // i18n: code
  const input = h("input.input", { value: formatPairs(pairs), placeholder, "aria-label": label, spellcheck: false });
  input.addEventListener("change", () => {
    onChange(parsePairs(input.value));
    input.value = formatPairs(parsePairs(input.value));
  });
  return h("div.field", h("label.field-label", { "data-tip": tip }, label), input);
}

/** The site's categories as ticks: none ticked means every one (``null``). */
function categoriesField(label, value, categories, onChange, { tip, one = false } = {}) {
  const chosen = value == null ? [] : [].concat(value);
  const ticks = categories.map((name) => {
    const box = h("input", { type: one ? "radio" : "checkbox", name: label, checked: chosen.includes(name), value: name });
    box.addEventListener("change", () => {
      const next = [...ticks].filter((box) => box.checked).map((box) => box.value);
      onChange(one ? next[0] : next.length ? next : null);
    });
    return box;
  });
  return h("div.field", h("label.field-label", { "data-tip": tip }, label, one ? "" : h("span.muted", t(" (none: every one)"))),
    h("div.check-grid", ticks.map((box) => h("label.check", box, ` ${box.value}`))));
}

/** Several of a few fixed values, as ticks, each by its words. */
function ticksField(label, value, choices, labels, onChange, tip, empty) {
  const chosen = new Set(value || []);
  const ticks = choices.map((choice) => {
    const box = h("input", { type: "checkbox", checked: chosen.has(choice), value: choice });
    box.addEventListener("change", () => onChange(choices.filter((c, i) => ticks[i].checked)));
    return box;
  });
  return h("div.field", h("label.field-label", { "data-tip": tip }, label, empty ? h("span.muted", ` ${empty}`) : ""),
    h("div.check-grid", ticks.map((box, i) => h("label.check", box, ` ${wordsFor(labels, choices[i])}`))));
}

/** A property's label: its own title where one was given (pydantic's ``Field(title=)``),
 * else its name in words -- pydantic's made-up title only says the name in Title Case. */
export function labelOf(key, prop) {
  const madeUp = key.split("_").map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
  return prop.title && prop.title !== madeUp ? prop.title : words(key);
}

/** A control for one schema property; ``onChange`` gets the new value. */
export function schemaField(key, prop, value, onChange, { categories = [], label = labelOf(key, prop) } = {}) {
  const { type, choices, nullable, categories: fromSite, itemChoices, labels } = kindOf(prop);
  const tip = prop.description;
  const empty = prop["x-empty"]; // what leaving it empty means, where the schema says
  const current = value === undefined ? emptyOf(prop) : value;
  if (fromSite) return categoriesField(label, current, categories, onChange, { tip, one: type === "string" && !nullable });
  if (type === "boolean") return check(label, current, onChange, tip);
  if (type === "choice") return select(label, choices.map((c) => [c, String(wordsFor(labels, c))]), current, onChange, tip);
  if (itemChoices) return ticksField(label, current, itemChoices, labels, onChange, tip, empty);
  if (type === "array") return listField(label, current, onChange, { tip, placeholder: empty });
  if (type === "pairs") return pairsField(label, current, onChange, { tip });
  const numeric = type === "integer" || type === "number";
  const input = h("input.input", { type: numeric ? "number" : "text", value: current ?? "", "aria-label": label,
    spellcheck: false, min: prop.minimum, max: prop.maximum, placeholder: nullable ? empty || t("(none)") : "" });
  input.addEventListener("change", () => {
    const raw = input.value;
    onChange(nullable && raw === "" ? null : numeric ? Number(raw) : raw);
  });
  return h("div.field", h("label.field-label", { "data-tip": tip }, label), input);
}

/** Every property of a schema as fields; ``onChange`` gets the whole new set of values:
 * each change on top of the ones before it, whether or not the caller redraws the form. */
export function schemaForm(schema, values, onChange, options = {}) {
  let current = { ...values };
  return h("div.stack", Object.entries(schema.properties || {}).map(([key, prop]) =>
    schemaField(key, prop, values[key], (v) => {
      current = { ...current, [key]: v };
      onChange(current);
    }, options)));
}

/**
 * A Browse… button that asks for a path in the system's own dialog, on the computer the
 * app runs on: ``folder`` true for a folder, else a file; ``title`` the dialog's,
 * ``tip`` the button's. ``onPath(path)`` gets the path chosen. While the dialog is open
 * the button closes it instead: one that opened behind other windows would otherwise
 * keep waiting, unseen.
 */
export function browseButton(app, { folder = false, title, tip, onPath }) {
  let open = false;
  const button = h("button.button", { type: "button", "data-tip": tip, onclick: async () => {
    if (open) {
      app.api.op("pick_close").catch((err) => app.toast(err.message, "error"));
      return;
    }
    open = true;
    button.textContent = t("Close the dialog");
    button.setAttribute("data-tip", t("The system's dialog is open on this computer, perhaps behind other windows: " +
      "answer it there, or click here to close it."));
    try {
      const r = await app.api.op(folder ? "pick_folder" : "pick_file", { title });
      if (r.path) onPath(r.path);
    } catch (err) {
      app.toast(err.message, "error");
    } finally {
      open = false;
      button.textContent = t("Browse…");
      button.setAttribute("data-tip", tip);
    }
  } }, t("Browse…"));
  return button;
}

/** A text field with a Browse… button that opens the system's folder dialog;
 * ``required: false`` where leaving it empty means something (the usual folder). */
export function folderField(app, { label = t("Folder"), value = "", placeholder = "", onPick, required = true } = {}) {
  const input = h("input.input", { value, placeholder, "aria-label": label, spellcheck: false, required });
  const browse = browseButton(app, { folder: true, title: label, tip: t("Choose the folder in your system's own dialog"),
    onPath: (path) => {
      input.value = path;
      // As typing would: forms listen for either.
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
      onPick?.(path);
    } });
  return { input, element: h("div.field", h("label.field-label", label), h("div.input-row", input, browse)) };
}

/** Mark the control a refusal's field path points at -- the nearest element whose
 * ``data-field-path`` (dotted) the path starts with -- and clear any marked before. */
export function markInvalid(root, path = []) {
  root.querySelectorAll(".invalid[data-field-path]").forEach((el) => el.classList.remove("invalid"));
  for (let n = path.length; n > 0; n -= 1) {
    const el = root.querySelector(`[data-field-path="${path.slice(0, n).join(".")}"]`); // i18n: code
    if (el) {
      el.classList.add("invalid");
      el.scrollIntoView?.({ block: "nearest" });
      return;
    }
  }
}

/** A section's less-used choices: closed unless ``open`` (something inside is set). */
export function more(label, open, ...children) {
  return h("details.more", { open: !!open }, h("summary", label), h("div.stack", children));
}

/** A one-line summary that redraws: ``line()`` is called again on ``refresh``. */
export function liveSummary(line) {
  const el = h("span.muted");
  const refresh = () => fill(el, line());
  refresh();
  return { el, refresh };
}
