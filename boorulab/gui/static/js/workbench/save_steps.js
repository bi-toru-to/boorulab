// What a save does besides the library's own sections, each from a registry an extension
// adds to: the tag file's steps, the code that makes some files' outputs (a video
// resizer, another image library), and further steps a save goes through. All three are
// one list -- each entry a name and its settings, with a form made from their schema.

import { h, fill } from "../core/dom.js";
import { startingValues, summarize, schemaForm, words } from "../core/form.js";

import { N_, t } from "../core/i18n.js";
const MISSING = N_("Not available: the extension that adds it is not loaded.");

/**
 * A list of named entries, each `{[key]: name, ...settings}`, with a form for its
 * settings, ↑ ↓ when the order matters, a × and an "Add…" picker.
 *
 * `specs` maps a name to `{name, label?, help, schema}`; `groups` are the picker's
 * `[label, specs]` (an empty label for none); `once` offers each name only once;
 * `pathOf(item, i)` is the field path a refusal names it by.
 */
export function stepList({ items, key, specs, groups, onChange, pathOf, ordered = true, once = false,
  categories = [], addLabel = t("Add a step…") }) {
  let current = [...(items || [])];
  let editing = -1;
  const list = h("ol.plain.tag-steps");
  const picker = h("select.select", { "aria-label": addLabel.replace(/…$/, "") });
  const save = (next) => {
    current = next;
    onChange(current);
    draw();
  };
  const row = (item, i) => {
    const name = item[key];
    const spec = specs.get(name);
    const { [key]: _name, ...values } = item;
    const label = spec?.label || words(name);
    const summary = h("span.muted.tag-step-summary", spec ? summarize(spec.schema, values) : "");
    const move = (by) => {
      const next = [...current];
      [next[i], next[i + by]] = [next[i + by], next[i]];
      editing = -1;
      save(next);
    };
    const open = editing === i;
    return h("li.tag-step", { dataset: { fieldPath: pathOf(item, i) } },
      h("div.tag-step-head",
        h("button.link-button.tag-step-name", { type: "button", "aria-expanded": String(open),
          "data-tip": spec?.help || t(MISSING), onclick: () => { editing = open ? -1 : i; draw(); } }, label),
        summary,
        h("span.row-actions",
          ordered ? [
            h("button.mini", { type: "button", "aria-label": t("Move {step} earlier", { step: label }), disabled: i === 0, onclick: () => move(-1) }, "↑"),
            h("button.mini", { type: "button", "aria-label": t("Move {step} later", { step: label }), disabled: i === current.length - 1,
              onclick: () => move(1) }, "↓")] : null,
          h("button.mini", { type: "button", "aria-label": t("Remove {step}", { step: label }),
            onclick: () => { editing = -1; save(current.filter((_, j) => j !== i)); } }, "×"))),
      open && spec ? h("div.indent", schemaForm(spec.schema, values, (next) => {
        current = current.map((s, j) => (j === i ? { [key]: name, ...next } : s));
        summary.textContent = summarize(spec.schema, next);
        onChange(current);
      }, { categories })) : null);
  };
  picker.addEventListener("change", () => {
    const spec = specs.get(picker.value);
    picker.value = "";
    if (!spec) return;
    editing = current.length;
    save([...current, { [key]: spec.name, ...startingValues(spec.schema, categories) }]);
  });
  const option = (r) => h("option", { value: r.name, title: r.help }, r.label || words(r.name));
  const draw = () => {
    fill(list, current.map(row));
    const taken = new Set(current.map((item) => item[key]));
    fill(picker, h("option", { value: "" }, addLabel), groups.map(([label, rows]) => {
      const offered = once ? rows.filter((r) => !taken.has(r.name)) : rows;
      if (!offered.length) return null;
      return label ? h("optgroup", { label }, offered.map(option)) : offered.map(option);
    }));
    picker.hidden = picker.options.length <= 1; // nothing left to add
  };
  draw();
  return h("div.stack", list, picker);
}

/** Under Images: code that makes some files' outputs in place of libvips or a copy --
 * an extension's video resizer, another library -- each for the file types it takes. */
export function handlersField(app, img, changed) {
  const rows = (app.catalog?.file_handlers || []).map((r) => ({ ...r,
    label: `${r.label} (${r.exts.join(", ")})`, schema: r.schema }));
  if (!rows.length && !(img.handlers || []).length) return null;
  return h("div.field", h("label.field-label", { "data-tip": t("Code from an extension that makes the output for some files. " +
      "Each file goes to the first entry here that takes its type, and the rest are resized as above or copied.") },
    t("Other code")),
  stepList({ items: img.handlers, key: "handler", specs: new Map(rows.map((r) => [r.name, r])),
    groups: [["", rows]], addLabel: t("Add code for some files…"),
    pathOf: (_, i) => `images.handlers.${i}`,
    onChange: (next) => { if (next.length) img.handlers = next; else delete img.handlers; changed(); } }));
}

/** Further steps a save goes through -- stages a recipe or an extension registered --
 * each once, with its settings; they run in their own order, after the files land. */
export function stagesSection(app, state, changed) {
  const rows = (app.catalog?.stages || []).map((s) => ({ ...s, schema: s.options_schema || { properties: {} } }));
  const items = Object.entries(state.stages || {}).map(([name, values]) => ({ stage: name, ...values }));
  if (!rows.length && !items.length) return null;
  return h("section.save-section", h("h3.section-title", t("Further steps")),
    h("p.field-help", t("Steps an extension adds, after the files land: each runs in its own place in the save.")),
    stepList({ items, key: "stage", specs: new Map(rows.map((r) => [r.name, r])), groups: [["", rows]],
      ordered: false, once: true, pathOf: (item) => `stages.${item.stage}`,
      onChange: (next) => {
        state.stages = Object.fromEntries(next.map(({ stage, ...values }) => [stage, values]));
        changed();
      } }));
}
