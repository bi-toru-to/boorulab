// The Save dialog's tag file section: the essentials -- which categories in what order,
// text before a category's tags, the separator, escaping, spaces, tags left out -- then
// "More steps", any tag op the library or an extension registered, each with a form
// made from its settings, and "Also set" for any other option an earlier save set.

import { h, fill } from "../core/dom.js";
import { browseButton, check, isSet, listField, optionHelp, schemaField, select, words } from "../core/form.js";
import { stepList } from "./save_steps.js";

import { N_, t } from "../core/i18n.js";
/** A site's tag categories, its own order first. */
function categoriesOf(site) {
  const order = site.tag_order?.length ? site.tag_order : site.categories.map((c) => c.name);
  return { order, all: [...order, ...site.categories.map((c) => c.name).filter((n) => !order.includes(n))] };
}

/** The home site's tag categories, its own order first. */
function siteCategories(app) {
  return categoriesOf(app.catalog.site);
}

/** Which categories, in what order: ``current`` a list, or undefined for what the box
 * beside ``same`` says (the site's own order, or the options above). */
function categoryPicker(site, current, onChange, { label, tip, same }) {
  const { order, all } = categoriesOf(site);
  let chosen = current;
  const box = h("div.category-order");
  const own = h("input", { type: "checkbox", checked: !chosen });
  const draw = () => {
    box.hidden = !chosen;
    if (!chosen) return;
    const rows = [...chosen, ...all.filter((n) => !chosen.includes(n))];
    fill(box, rows.map((name) => {
      const on = chosen.includes(name);
      const i = chosen.indexOf(name);
      const tick = h("input", { type: "checkbox", checked: on, "aria-label": name });
      tick.addEventListener("change", () => {
        const next = tick.checked ? [...chosen, name] : chosen.filter((n) => n !== name);
        if (!next.length) { tick.checked = true; return; }
        chosen = next;
        onChange(chosen);
        draw();
      });
      const move = (by) => {
        const next = [...chosen];
        [next[i], next[i + by]] = [next[i + by], next[i]];
        chosen = next;
        onChange(chosen);
        draw();
      };
      return h("div.category-row", { dataset: { cat: name } }, h("label.check", tick, ` ${name}`),
        on ? h("span.row-actions",
          h("button.mini", { type: "button", "aria-label": t("Move {category} earlier", { category: name }), disabled: i === 0, onclick: () => move(-1) }, "↑"),
          h("button.mini", { type: "button", "aria-label": t("Move {category} later", { category: name }), disabled: i === chosen.length - 1, onclick: () => move(1) }, "↓")) : null);
    }));
  };
  own.addEventListener("change", () => {
    chosen = own.checked ? undefined : [...order];
    onChange(chosen);
    draw();
  });
  draw();
  return h("div.field", h("label.field-label", { "data-tip": tip }, label), h("label.check", own, ` ${same(order)}`), box);
}

function categoriesField(app, state, changed) {
  return categoryPicker(app.catalog.site, state.tag_options.categories, (next) => {
    if (next) state.tag_options.categories = next; else delete state.tag_options.categories;
    changed();
  }, { label: t("Categories, in order"), tip: optionHelp(app, "tag_files", "categories"),
    same: (order) => t("The site's own order ({order})", { order: order.join(", ") }) });
}

/** Another database's site, for its categories: the home one's is in the catalogue. */
const otherSites = new Map();
function siteOf(app, db) {
  if (db === app.store.get("db")) return Promise.resolve(app.catalog.site);
  if (!otherSites.has(db)) {
    otherSites.set(db, app.api.op("catalog", { db }).then((c) => c.site, (err) => { otherSites.delete(db); throw err; }));
  }
  return otherSites.get(db);
}

/** Several sites: what one database's tag files do differently from the options above --
 * its own categories (sites name theirs apart), its own tags to leave out, or none. */
function bySiteField(app, state, changed) {
  const all = (state.tag_options_by_site ||= {});
  const dbs = [app.store.get("db"), ...(app.store.get("alsoDbs") || [])];
  return h("details.by-site", { open: Object.keys(all).some((db) => dbs.includes(db)) },
    h("summary", { "data-tip": t("A site's tag files can differ from the options above: its own categories, say, " +
      "where one site has a category another lacks.") }, t("Differently for one site")),
    dbs.map((db) => siteOptions(app, db, all, changed)));
}

function siteOptions(app, db, all, changed) {
  const own = () => all[db] || {};
  const put = (key, value) => {
    const next = { ...own() };
    if (value === undefined) delete next[key]; else next[key] = value;
    if (Object.keys(next).length) all[db] = next; else delete all[db];
    changed();
  };
  const cats = h("div.stack", h("p.muted", t("Loading…")));
  siteOf(app, db).then((site) => fill(cats, categoryPicker(site, own().categories, (next) => put("categories", next),
    { label: t("Categories, in order"), tip: optionHelp(app, "tag_files", "categories"), same: () => t("As above") })),
  (err) => fill(cats, h("p.error", err.message)));
  return h("div.stack.indent", { dataset: { fieldPath: `tag_options_by_site.${db}` } },
    h("h4.subsection-title", db),
    cats,
    listField(t("Leave out these tags instead"), own().remove_tags, (v) => put("remove_tags", v?.length ? v : undefined),
      { placeholder: t("As above"), tip: optionHelp(app, "tag_files", "remove_tags") }),
    check(t("No tag files for this site's pictures"), own().enabled === false, (off) => put("enabled", off ? false : undefined)));
}

/** Text before every tag of a category: "by " before each artist, say. */
function prefixesField(app, state, changed) {
  const site = app.catalog.site;
  const order = site.tag_order?.length ? site.tag_order : site.categories.map((c) => c.name);
  const prefixes = () => state.tag_options.prefixes || {};
  const rows = order.map((name) => {
    const input = h("input.input", { value: prefixes()[name] || "", "aria-label": t("Before each {category} tag", { category: name }),
      placeholder: name === "artist" ? "by " : "", spellcheck: false });
    input.addEventListener("input", () => {
      const next = { ...prefixes(), [name]: input.value };
      if (!input.value) delete next[name];
      if (Object.keys(next).length) state.tag_options.prefixes = next; else delete state.tag_options.prefixes;
      changed();
    });
    return h("div.prefix-row", { dataset: { cat: name } }, h("span.cat-dot"), h("span.prefix-name", name), input);
  });
  const any = Object.keys(prefixes()).length > 0;
  return h("details.prefixes", { open: any },
    h("summary", { "data-tip": optionHelp(app, "tag_files", "prefixes") }, t("Text before a category's tags")),
    h("p.field-help", t("Typed before each tag of that category, e.g. “by ” for artists writes “by painter a” in place of the tag, " +
      "rather than adding a second one.")), rows);
}

/** A file of tags to leave out, kept wherever it is and read at each save. */
function removeFileField(app, state, changed) {
  const o = state.tag_options;
  const input = h("input.input", { value: o.remove_tags_file || "", "aria-label": t("File of tags to leave out"),
    placeholder: t("No file"), spellcheck: false });
  const apply = () => {
    if (input.value.trim()) o.remove_tags_file = input.value.trim(); else delete o.remove_tags_file;
    changed();
  };
  input.addEventListener("change", apply);
  const browse = browseButton(app, { title: t("Choose a file of tags to leave out"),
    tip: t("Choose the file in your system's own dialog"),
    onPath: (path) => { input.value = path; apply(); } });
  return h("div.field", h("label.field-label", { "data-tip": optionHelp(app, "tag_files", "remove_tags_file") },
    t("And the tags listed in a file")), h("div.input-row", input, browse));
}

/** What the essentials above already say, so "Add a step…" does not offer them twice. */
const IN_THE_FORM = new Set(["categories", "join"]);
/** The tiers steps run in, in the order they run. */
const TIERS = [["tag", N_("Each tag")], ["source", N_("Tags added from the post")], ["post", N_("Each file's list")],
  ["each", N_("Every entry, added ones too")], ["line", N_("The whole line")]];
/** The tag file options the section shows itself; any other one already set shows under "Also set". */
const TAG_ESSENTIALS = new Set(["enabled", "tag_sep", "categories", "topical_only", "prefixes", "replace_underscores",
  "escape", "remove_tags", "remove_tags_file", "write_tag_counts", "steps"]);
/** Shown with their own controls when several sites are searched. */
const SITES_ESSENTIALS = new Set(["other_sites", "other_sites_name"]);
const OTHER_SITES_NAME = "{name}.{database}.txt";
/** The words the dialog had for the other options, when it showed them all. */
const TAG_LABELS = { include_rating_tag: N_("The rating as a tag"), remove_parentheses: N_("Remove parentheses"),
  prepend_tags: N_("Before each file's tags"), append_tags: N_("After them"), replace_tags: N_("Rename tags (tag=written as)"),
  reorder_tags: N_("Group the tags by category"), dedupe: N_("Each tag once per file") };

/** More steps: any tag op the library or an extension registered, in order, each with a
 * form made from its settings. */
function stepsField(app, o, changed) {
  const ops = new Map((app.catalog?.tag_ops || []).map((r) => [r.name, r]));
  const known = new Set(TIERS.map(([tier]) => tier));
  const offered = [...ops.values()].filter((r) => !IN_THE_FORM.has(r.name));
  const groups = [...TIERS.map(([tier, label]) => [tier, t(label)]), ["", t("Other")]].map(([tier, label]) =>
    [label, offered.filter((r) => (tier ? r.tier === tier : !known.has(r.tier)))]);
  return h("div.field", h("label.field-label", { "data-tip": optionHelp(app, "tag_files", "steps") }, t("More steps")),
    h("p.field-help", t("Anything else, in this order: every step the library has, and any an extension adds.")),
    stepList({ items: o.steps, key: "op", specs: ops, groups, categories: siteCategories(app).all,
      pathOf: (_, i) => `tag_options.steps.${i}`,
      onChange: (next) => { if (next.length) o.steps = next; else delete o.steps; changed(); } }));
}

/** "Also write each other site's tags", and with it what those files are called. */
function otherSitesFields(app, o, set) {
  const input = h("input.input", { value: o.other_sites_name ?? OTHER_SITES_NAME, spellcheck: false,
    placeholder: OTHER_SITES_NAME, "aria-label": t("Other sites' tag file names"), dataset: { fieldPath: "tag_options.other_sites_name" } });
  input.addEventListener("change", () => set("other_sites_name", OTHER_SITES_NAME)(input.value.trim() || OTHER_SITES_NAME));
  const name = h("div.field.indent", h("label.field-label", { "data-tip": optionHelp(app, "tag_files", "other_sites_name") },
    t("Other sites' tag file names")), input);
  name.hidden = !(o.other_sites ?? false);
  const box = check(t("Also write each other site's tags"), o.other_sites ?? false, (on) => {
    set("other_sites", false)(on);
    name.hidden = !on;
  }, optionHelp(app, "tag_files", "other_sites"));
  return h("div.stack", box, name);
}

/** Options the section does not show that a save, preset or collection already set:
 * each with its own control and a ×, so nothing set is ever hidden. */
function alsoSetField(app, o, changed) {
  const props = app.catalog?.save_options?.tag_files?.properties || {};
  const box = h("div.stack");
  const draw = () => {
    const shown = Object.entries(props).filter(([key, prop]) => !TAG_ESSENTIALS.has(key)
      && !(app.qc?.multi && SITES_ESSENTIALS.has(key)) && isSet(prop, o[key]));
    fill(box, shown.length ? [h("h4.subsection-title", t("Also set")), shown.map(([key, prop]) => {
      const label = TAG_LABELS[key] ? t(TAG_LABELS[key]) : words(key);
      return h("div.also-set", schemaField(key, prop, o[key], (v) => { o[key] = v; changed(); }, { label }),
        h("button.mini", { type: "button", "aria-label": t("Back to the default: {option}", { option: label }), "data-tip": t("Back to the default"),
          onclick: () => { delete o[key]; draw(); changed(); } }, "×"));
    })] : null);
  };
  draw();
  return box;
}

/** The escaping choices, each saying which characters it puts a backslash before. */
const ESCAPES = [
  ["none", N_("None: plain text")],
  ["comfyui", N_("For ComfyUI: ( )")],
  ["a1111", N_("For A1111: ( ) [ ]")],
  ["prompt_control", N_("For Prompt Control: \\ ( ) [ ] : | < > #")],
];

/** The Save dialog's tag files: whether to write them, and how. With toggle false, only
 * the how -- for editing tag-file options on their own (app.ui.tagFiles). */
export function tagSection(app, state, changed, { toggle: withToggle = true } = {}) {
  const o = state.tag_options;
  const set = (key, fallback) => (value) => {
    if (value === fallback || (Array.isArray(value) && !value.length)) delete o[key]; else o[key] = value;
    changed();
  };
  const options = h("div.stack.indent", { hidden: !state.tag_files },
    categoriesField(app, state, changed),
    check(t("Only what the picture shows"), o.topical_only ?? false, set("topical_only", false),
      optionHelp(app, "tag_files", "topical_only")),
    prefixesField(app, state, changed),
    h("div.field-row",
      select(t("Between tags"), [[", ", t("Comma and space")], [" ", t("[separator] Space")], [",", t("Comma")]], o.tag_sep ?? ", ",
        set("tag_sep", ", "), optionHelp(app, "tag_files", "tag_sep")),
      select(t("Escaping"), ESCAPES.map(([value, label]) => [value, t(label)]), o.escape ?? "none", set("escape", "none"), optionHelp(app, "tag_files", "escape"))),
    check(t("Spaces instead of underscores"), o.replace_underscores ?? true, set("replace_underscores", true),
      optionHelp(app, "tag_files", "replace_underscores")),
    listField(t("Leave out these tags"), o.remove_tags, set("remove_tags", undefined),
      { placeholder: "tagme, *_(artwork)", tip: optionHelp(app, "tag_files", "remove_tags") }), // i18n: code
    removeFileField(app, state, changed),
    h("p.field-help", t("Tag names, where * matches any run of characters. To leave out every tag of a kind (e.g. every " +
      "artist), untick its category above.")),
    stepsField(app, o, changed),
    alsoSetField(app, o, changed),
    // Several sites searched: every other site holding a picture can write its own too,
    // and any of them can write theirs differently.
    app.qc?.multi ? otherSitesFields(app, o, set) : null,
    app.qc?.multi ? bySiteField(app, state, changed) : null);
  if (!withToggle) { options.hidden = false; return options; }
  const toggle = check(t("A tag file beside each file"), state.tag_files, (on) => {
    state.tag_files = on;
    options.hidden = !on;
    changed();
  }, t("A .txt of the post's tags beside each file, named after it."));
  return h("div.stack", toggle, options);
}
