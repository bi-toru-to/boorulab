// Controls for filter values, chosen by the registry's widget hint (FieldSpec.widget)
// and the value's type. A filter registered later gets a control here with no UI
// edit; a new widget type is one app.registerWidget(type, create) away.
//
// create(field, value, onChange, app) returns an element; onChange(value) is called
// with the new value, or null to unset the filter.

import { h } from "./dom.js";

import { N_, t, tn } from "./i18n.js";
/** An example for an empty field, as the search bar has one: the filter's own
 * examples first, else one that fits its name and unit. */
const HINTS = [
  [/^(require)$/, "forest, river | lake"], [/^(exclude)$/, "night, rain"], // i18n: code (tags)
  [/score/, "50"], [/fav_count/, "20"], [/up_ratio/, "0.9"], [/area/, "1000000 (1 MP)"], // i18n: code
  [/aspect/, "1.5"], [/width/, "1920"], [/height/, "1080"], [/file_size/, "2000000 (2 MB)"], // i18n: code
  [/duration/, "30"], [/tags$/, "40"], [/_date$/, "2021-06"], [/ids$/, "12345, 67890"],
  [/^pools$/, N_("pool name or id")], [/^in_pool$/, "categories=series; min_post_count=10"], // i18n: code
];

export function hintFor(field) {
  if (field.examples?.length) return t("e.g. {example}", { example: field.examples[0] });
  const hit = HINTS.find(([pattern]) => pattern.test(field.name || ""));
  return hit ? t("e.g. {example}", { example: t(hit[1]) }) : "";
}

function inputFor(field, value, onChange, attrs = {}) {
  const input = h("input.input", {
    value: value ?? "",
    "aria-label": field.label,
    placeholder: hintFor(field),
    ...attrs,
  });
  input.addEventListener("change", () => {
    const raw = input.value.trim();
    onChange(raw === "" ? null : (attrs.parse ? attrs.parse(raw) : raw));
  });
  return input;
}

function numberWidget(field, value, onChange) {
  const isFloat = field.type === "float";
  const input = inputFor(field, value, (v) => onChange(v), {
    type: "number",
    inputmode: isFloat ? "decimal" : "numeric",
    step: isFloat ? "any" : "1",
    min: field.ge ?? field.gt ?? undefined,
    max: field.le ?? field.lt ?? undefined,
    parse: (raw) => (isFloat ? parseFloat(raw) : parseInt(raw, 10)),
  });
  return field.unit ? h("span.with-unit", input, h("span.unit", field.unit)) : input;
}

function sliderWidget(field, value, onChange) {
  const min = field.ge ?? 0;
  const max = field.le ?? 1;
  const out = h("output.slider-value", value ?? "–");
  const range = h("input.range", {
    type: "range", min, max, step: (max - min) / 100, value: value ?? min,
    "aria-label": field.label,
  });
  range.addEventListener("input", () => { out.textContent = range.value; });
  range.addEventListener("change", () => onChange(parseFloat(range.value)));
  return h("span.slider", range, out);
}

function dateWidget(field, value, onChange) {
  return inputFor(field, value, onChange, {
    placeholder: t("2021, 2021-06 or 2021-06-30"), pattern: "\\d{4}(-\\d{2}(-\\d{2})?)?",
  });
}

function choicesWidget(field, value, onChange) {
  const chosen = new Set(value || []);
  const box = h("div.choices", { role: "group", "aria-label": field.label });
  for (const choice of field.choices || []) {
    const button = h("button.choice", {
      type: "button", "aria-pressed": String(chosen.has(choice)),
      onclick: () => {
        if (chosen.has(choice)) chosen.delete(choice); else chosen.add(choice);
        button.setAttribute("aria-pressed", String(chosen.has(choice)));
        onChange(chosen.size ? [...chosen] : null);
      },
    }, choice);
    box.append(button);
  }
  if (!field.choices?.length) {
    return listWidget(field, value, onChange);
  }
  return box;
}

/** A membership value of several groups -- list:a list:b, pool:a pool:b, asking for posts
 * in every one -- which a single control cannot say: what it asks, and where it changes. */
export function groupsNote(value) {
  if (!(value || []).some(Array.isArray)) return null;
  return h("p.field-help", t("In {groups}; change it in the search text.", {
    groups: value.map((g) => [].concat(g).join(t(" or "))).join(t(", and in ")) }));
}

function listWidget(field, value, onChange) {
  return groupsNote(value) || inputFor(field, Array.isArray(value) ? value.join(", ") : value, onChange, {
    parse: (raw) => raw.split(",").map((s) => s.trim()).filter(Boolean),
  });
}

/** Post ids or md5s: a box for many, one per line or separated by commas or spaces. */
function idListWidget(field, value, onChange) {
  const box = h("textarea.input.id-list", { rows: 3, spellcheck: false, "aria-label": field.label,
    placeholder: t("12345, 67890, or one per line") }, Array.isArray(value) ? value.join("\n") : (value ?? ""));
  const count = h("span.field-help");
  const parse = () => box.value.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);
  const show = () => { const n = parse().length; count.textContent = n ? tn("{n} value", "{n} values", n) : ""; };
  box.addEventListener("input", show);
  box.addEventListener("change", () => { const items = parse(); onChange(items.length ? items : null); });
  show();
  return h("div.stack", box, count);
}

function tristateWidget(field, value, onChange) {
  const box = h("div.segmented", { role: "radiogroup", "aria-label": field.label });
  const options = [[t("Any"), null], [t("Yes"), true], [t("No"), false]];
  for (const [label, v] of options) {
    const button = h("button.segment", {
      type: "button", role: "radio", "aria-checked": String(value === v || (v === null && value == null)),
      onclick: () => {
        box.querySelectorAll(".segment").forEach((b) => b.setAttribute("aria-checked", "false"));
        button.setAttribute("aria-checked", "true");
        onChange(v);
      },
    }, label);
    box.append(button);
  }
  return box;
}

/** A nested query -- a pool query, the posts a pool must hold -- as the criteria text a
 * command line takes, e.g. categories=series; any_post=(require=cat; min_score=100): a
 * query inside one in parentheses. The library writes the same (options.criteria_text),
 * and what is typed is sent as it stands for it to read. */
export function criteriaText(value) {
  if (!value || typeof value !== "object") return value ?? "";
  const keys = Object.keys(value);
  if (keys.length === 2 && "at_least" in value && "query" in value) {
    return [`at_least=${value.at_least}`, criteriaText(value.query)].filter(Boolean).join("; ");
  }
  const shown = (v) => (Array.isArray(v) ? v.join(", ") : v && typeof v === "object" ? `(${criteriaText(v)})` : String(v));
  return keys.map((key) => `${key}=${shown(value[key])}`).join("; ");
}

function queryWidget(field, value, onChange) {
  return inputFor(field, criteriaText(value), onChange, { spellcheck: false });
}

/** A pool search, with what it can say beneath it: each pool filter, its help and an
 * example; a click adds it to the box. The list is the library's, extensions' included. */
function poolQueryWidget(field, value, onChange, app) {
  const input = queryWidget(field, value, onChange);
  const add = (row) => {
    const text = input.value.trim();
    input.value = `${text}${text && !text.endsWith(";") ? "; " : text ? " " : ""}${row.name}=`;
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
  };
  const rows = app?.catalog?.pool_filters || [];
  return h("div.stack", input, rows.length ? poolGuide(rows, add) : null);
}

/** "What a pool search can say": one line per pool filter -- ``name=example`` and what it
 * does. ``add``, given, makes each name a button that adds it to a pool search. */
export function poolGuide(rows, add = null) {
  return h("details.template-help", h("summary", t("What a pool search can say")),
    h("p.field-help", t("Separate criteria with semicolons, e.g. categories=series; min_post_count=10. A query " +
      "inside one goes in parentheses, e.g. any_post=(require=cat; min_score=100) or " +
      "frac_posts=(at_least=0.9; ratings=safe).")),
    h("table.table.pool-guide", h("tbody", rows.map((row) => h("tr",
      h("td", add ? h("button.token", { type: "button", "data-tip": t("Add {name}= to the pool search", { name: row.name }),
        onclick: () => add(row) }, `${row.name}=`) : h("code", `${row.name}=`)),
      h("td", h("strong", row.label), row.help ? ` -- ${row.help}` : "",
        // Fixed values are values, not words: shown as code, apart from the help.
        row.values?.length ? [" ", h("span.muted", t("One of ")), row.values.flatMap((v, i) =>
          [i ? ", " : "", h("code.value", v)])] : null,
        row.example ? [" ", h("span.muted", "e.g. "), h("code", `${row.name}=${row.example}`)] : null))))));
}

/** One of a few fixed values (``FieldSpec.choices``), with "none" when the field may be
 * left unset; a field offering no choices is a text box. */
function selectWidget(field, value, onChange) {
  if (!field.choices?.length) return textWidget(field, value, onChange);
  const select = h("select.input", { "aria-label": field.label },
    field.default == null ? h("option", { value: "" }, t("(none)")) : null,
    field.choices.map((c) => h("option", { value: String(c), selected: String(c) === String(value ?? "") }, String(c))));
  select.addEventListener("change", () => onChange(select.value === "" ? null : select.value));
  return select;
}

function textWidget(field, value, onChange) {
  return inputFor(field, value, onChange, { spellcheck: false });
}

export const CORE_WIDGETS = {
  number: numberWidget,
  slider: sliderWidget,
  date: dateWidget,
  multiselect: choicesWidget,
  select: selectWidget,
  grouping: selectWidget,
  toggle: tristateWidget,
  tristate: tristateWidget,
  tags: textWidget,
  idlist: idListWidget,
  "pool-picker": listWidget,
  "query:post": queryWidget,
  "query:pool": poolQueryWidget,
  "query:post-fraction": queryWidget,
  search: textWidget,
  template: textWidget,
};

/** The control for a filter field: by widget hint, then by value type, then text. */
export function createWidget(app, field, value, onChange) {
  const hint = field.widget || "";
  const byType = { int: "number", float: "number", bool: "toggle", set: "multiselect",
    list: "idlist" }[field.type];
  const registered = app.contrib.widgets.get(hint) || app.contrib.widgets.get(byType);
  const create = registered?.create || textWidget;
  return create(field, value, onChange, app);
}
