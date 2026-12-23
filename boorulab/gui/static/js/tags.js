// The Tags screen: look a tag up -- its category, how many posts carry it, its old
// names, the tags that go with it -- check a prompt against the site's tags, and write
// the files other tools read (an autocomplete list, wildcard files). The tag search is
// the same as the search box's suggestions.

import { h, num, fill, debounce, copyText } from "./core/dom.js";
import { loadingBar, setLoading, tagButton } from "./workbench/panels.js";
import { folderField } from "./core/form.js";
import { databasePicker } from "./workbench/sites.js";

import { t, tn } from "./core/i18n.js";
const PROMPT = "\u0000prompt";
const EXPORT = "\u0000export";

export function tagsScreen(container, app) {
  const search = h("input.input", { type: "search", placeholder: t("Find a tag: sky, forest…"), "aria-label": t("Find a tag"),
    spellcheck: false, autocomplete: "off" });
  const category = h("select.select", { "aria-label": t("Category") });
  const results = h("ul.plain.master-items.tag-results", { "aria-label": t("Tags found") });
  const listBody = h("div.stack", h("h2.screen-title", t("Tags")), search, category, results,
    h("ul.plain.master-items.master-foot",
      h("li", h("button.master-item", { type: "button", dataset: { entry: PROMPT }, onclick: () => open(PROMPT) },
        h("span.master-name", t("Check a prompt")), h("span.muted", t("Unknown tags, old names, rare ones")))),
      h("li", h("button.master-item", { type: "button", dataset: { entry: EXPORT }, onclick: () => open(EXPORT) },
        h("span.master-name", t("Export for other tools")), h("span.muted", t("Autocomplete lists, wildcard files"))))));
  const detailBody = h("div");
  const list = h("nav.master-list", { "aria-label": t("Tags") }, loadingBar(), databasePicker(app, { live: false }), listBody);
  const detail = h("section.master-detail", { "aria-live": "polite" }, loadingBar(), detailBody);
  container.append(h("div.master", list, detail));
  let selected = null;
  let seq = 0;

  const busy = async (el, work) => {
    setLoading(el, true);
    try { return await work(); } finally { setLoading(el, false); }
  };

  const drawCategories = () => fill(category, h("option", { value: "" }, t("Every category")),
    (app.catalog?.site.categories || []).map((c) => h("option", { value: c.name }, c.name)));

  const find = debounce(async () => {
    const needle = search.value.trim();
    const mine = ++seq;
    if (!needle) { fill(results); return; }
    try {
      const found = await busy(list, () => app.api.op("suggest", { db: app.store.get("db"), needle, limit: 60 }));
      if (mine !== seq) return;
      const shown = category.value ? found.filter((hit) => hit.category === category.value) : found;
      fill(results, shown.length ? shown.map((hit) => h("li",
        { dataset: { context: "tag", tag: hit.name, cat: hit.category } },
        h("button.master-item.tag-result", { type: "button", "aria-current": String(hit.name === selected),
          onclick: () => open(hit.name) },
        h("span.master-name", h("span.cat-dot"), hit.name), h("span.muted", tn("{category}, {n} post", "{category}, {n} posts", hit.post_count, { category: hit.category })))))
        : h("li.muted", t("No tag has that in its name.")));
    } catch (err) { fill(results, h("li.error", err.message)); }
  }, 250);
  search.addEventListener("input", find);
  category.addEventListener("change", find);

  const open = (what) => {
    selected = what;
    list.querySelectorAll(".master-item").forEach((b) => b.setAttribute("aria-current",
      String(b.dataset.entry === what || (!b.dataset.entry && b.closest("li")?.dataset.tag === what))));
    if (what === PROMPT) promptPage(app, detailBody);
    else if (what === EXPORT) exportPage(app, detailBody);
    else tagPage(app, detailBody, detail, what, open);
  };

  // "Show in Tags" from anywhere: the tag asked for, kept in the store until shown.
  const focus = () => {
    const name = app.store.get("tagFocus");
    if (!name) return;
    app.store.set({ tagFocus: null });
    search.value = name;
    find();
    open(name);
  };
  const offs = [
    app.store.on("tagFocus", focus),
    app.store.on("catalog", () => { drawCategories(); find(); if (selected) open(selected); }),
  ];
  drawCategories();
  fill(detailBody, h("div.empty", h("p", t("Find a tag on the left to see it in full.")),
    h("p.muted", t("Its category and count, the old names that now mean it, and the tags that go with it."))));
  focus();
  return {
    show() { requestAnimationFrame(() => search.focus({ preventScroll: true })); },
    destroy() { offs.forEach((off) => off()); },
  };
}

async function tagPage(app, body, detail, name, open) {
  const db = app.store.get("db");
  setLoading(detail, true);
  let tag;
  try { tag = await app.api.op("tag", { db, name }); } catch (err) {
    setLoading(detail, false);
    fill(body, h("p.error", err.message));
    return;
  }
  if (!tag.known) {
    setLoading(detail, false);
    fill(body, h("h2.screen-title", name), h("p", t("The site has no tag of that name.")),
      tag.suggestions.length ? [h("p.muted", t("Did you mean:")), h("div.tag-list", tag.suggestions.map((s) =>
        tagButton(app, s.name, s.category, null, { onClick: () => open(s.name) })))] : null);
    return;
  }
  const related = h("div.tag-list", h("p.muted", t("Finding the tags that go with it…")));
  fill(body,
    h("header.detail-head", h("div.detail-title",
      h("h2.screen-title", { dataset: { cat: tag.category } }, h("span.cat-dot"), tag.name),
      h("div.button-row",
        h("button.button.primary", { type: "button", "data-tip": t("Search for this tag alone in the Workbench."),
          onclick: () => { app.qc.setText(tag.name, { now: true }); app.emit("show-screen", "workbench"); } }, t("Search for it")),
        h("button.button", { type: "button", "data-tip": t("Add it to the current search."),
          onclick: () => app.qc.addTerm(tag.name) }, t("Require")),
        h("button.button", { type: "button", "data-tip": t("Leave its posts out of the current search."),
          onclick: () => app.qc.addTerm(`-${tag.name}`) }, t("Exclude")),
        h("button.button", { type: "button", onclick: () => copyText(tag.name).then(() => app.toast(t("Copied."), "ok")) }, t("Copy")))),
      h("p.muted", tn("{category}, on {n} post.", "{category}, on {n} posts.", tag.post_count, { category: tag.category }))),
    tag.asked ? h("p.warn", t("“{old}” is an old name: the site now calls it {name}.", { old: tag.asked, name: tag.name })) : null,
    tag.old_names.length ? [h("h3.section-title", t("Old names that now mean it")),
      h("p.old-names", tag.old_names.join(", "))] : null,
    h("h3.section-title", { "data-tip": t("The tags most characteristic of its posts: common among them and rarer elsewhere.") },
      t("Goes with")),
    related);
  try {
    const r = await app.memo("related", { db, query: { require: tag.name }, limit: 60 }, { channel: "tag-related" });
    fill(related, r.tags.filter((other) => other.name !== tag.name).map((other) => tagButton(app, other.name, other.category,
      h("span.tag-count", { "data-tip": t("On {share}% of its posts, {lift}× as often as elsewhere.",
        { share: Math.round(other.share * 100), lift: other.lift.toFixed(1) }) },
        ` ${Math.round(other.share * 100)}%`), { onClick: () => open(other.name) })));
  } catch (err) {
    if (err.status !== 409) fill(related, h("p.error", err.message));
  } finally { setLoading(detail, false); }
}

function promptPage(app, body) {
  const text = h("textarea.input.prompt-input", { rows: 5, spellcheck: false, "aria-label": t("Prompt"),
    placeholder: t("forest, (blue sky:1.2), river, hi res") });
  const syntax = h("select.select", { "aria-label": t("Prompt syntax") },
    ["comfyui", "a1111", "prompt_control"].map((s) => h("option", { value: s }, { comfyui: t("ComfyUI"), a1111: "A1111",
      prompt_control: t("Prompt Control") }[s])));
  const rare = h("input.input", { type: "number", min: 0, value: 100, "aria-label": t("Rare below") });
  const out = h("div.stack", { "aria-live": "polite" });
  let seq = 0;
  const PROBLEMS = { unknown: t("not a tag on this site"), alias: t("an old name"), unescaped: t("brackets not escaped"),
    unused: t("on no posts"), rare: "rare", duplicate: "repeated" };
  const check = debounce(async () => {
    const mine = ++seq;
    try {
      const r = await app.api.op("prompt_check", { db: app.store.get("db"), text: text.value,
        syntax: syntax.value, rare_below: Number(rare.value) || 0 });
      if (mine !== seq) return;
      if (!r.terms.length) { fill(out); return; }
      const copyRow = (label, value, tip) => h("div.copy-row", h("button.button", { type: "button", "data-tip": tip,
        onclick: () => copyText(value).then(() => app.toast(t("Copied."), "ok")) }, label), h("pre.copy-preview", value));
      fill(out, h("p", h("strong", r.summary), "."),
        h("table.table.compact", h("thead", h("tr", [t("Term"), t("Tag"), t("Posts"), ""].map((label) => h("th", { scope: "col" }, label)))),
          h("tbody", r.terms.filter((term) => term.kind === "tag").map((term) => h("tr", { class: term.problem ? "has-problem" : undefined },
            h("td", h("code", term.text)), h("td", term.known ? h("button.link-button", { type: "button",
              onclick: () => app.emit("show-tag", term.alias_of || term.meant || term.tag) }, term.alias_of || term.meant || term.tag) : "–"),
            h("td.num", term.post_count != null ? num(term.post_count) : ""),
            h("td", term.problem ? h("span.warn-text", PROBLEMS[term.problem] || term.problem) : h("span.ok", "fine"),
              term.alias_of ? ` → ${term.alias_of}` : "",
              term.suggestions?.length ? h("span.muted", ` ${t("Did you mean {tags}?", { tags: term.suggestions.map((s) => s.name).join(", ") })}`) : null))))),
        copyRow(t("Copy, cleaned"), r.cleaned, t("Old names replaced, escaping fixed, unknown tags dropped.")),
        r.fixed !== r.cleaned ? copyRow(t("Copy, with guesses"), r.fixed, t("As cleaned, but unknown tags replaced by the closest real tag in common use.")) : null);
    } catch (err) { if (mine === seq) fill(out, h("p.error", err.message)); }
  }, 400);
  for (const el of [text, syntax, rare]) el.addEventListener("input", check);
  syntax.addEventListener("change", check);
  fill(body, h("h2.screen-title", t("Check a prompt")),
    h("p.muted", t("Each term is checked against this site's tags: tags it has never heard of (with close real ones), " +
      "old names, brackets that need escaping, tags on few posts, and repeats.")),
    text,
    h("div.field-row", h("div.field", h("label.field-label", t("Prompt syntax")), syntax),
      h("div.field", h("label.field-label", { "data-tip": t("Flag tags on fewer posts than this.") }, t("Rare below")), rare)),
    out);
  text.focus();
}

function exportPage(app, body) {
  const kind = h("select.select", { "aria-label": t("What to write") },
    h("option", { value: "autocomplete" }, t("An autocomplete list (one CSV)")),
    h("option", { value: "wildcards" }, t("Wildcard files (a text file per category)")));
  const folder = folderField(app, { label: t("Into the folder"), placeholder: "C:/tools/tagcomplete/tags" });
  const file = h("input.input", { value: `${app.catalog?.site.name || "tags"}.csv`, "aria-label": t("File name"), spellcheck: false });
  const fileField = h("div.field", h("label.field-label", t("File name")), file);
  const min = h("input.input", { type: "number", min: 1, value: 20, "aria-label": t("Tags on at least") });
  const limit = h("input.input", { type: "number", min: 1, placeholder: t("No limit"), "aria-label": t("Most tags per file") });
  const limitField = h("div.field", h("label.field-label", t("Most tags per file")), limit);
  const spaces = h("input", { type: "checkbox" });
  const cats = (app.catalog?.site.categories || []).map((c) => [c.name, h("input", { type: "checkbox", checked: true })]);
  const sync = () => {
    const wild = kind.value === "wildcards";
    fileField.hidden = wild;
    limitField.hidden = !wild;
    spaces.checked = wild;
  };
  kind.addEventListener("change", sync);
  sync();
  const go = h("button.button.primary", { type: "button", onclick: async () => {
    const base = folder.input.value.trim().replace(/[\\/]+$/, "");
    const chosen = cats.filter(([, box]) => box.checked).map(([name]) => name);
    try {
      await app.api.op("tags_export", { db: app.store.get("db"), kind: kind.value,
        path: kind.value === "autocomplete" ? `${base}/${file.value.trim()}` : base,
        min_count: Number(min.value) || 1, spaces: spaces.checked, limit: Number(limit.value) || null,
        categories: chosen.length === cats.length && kind.value === "autocomplete" ? null : chosen });
      app.toast(t("Writing. It shows in Jobs, and the note it leaves when done opens the folder."), "ok");
    } catch (err) { app.toast(err.message, "error"); }
  } }, t("Write the files"));
  fill(body, h("h2.screen-title", t("Export for other tools")),
    h("p.muted", t("The site's tags as files other programs read: an autocomplete list for a prompt box's tag completion " +
      "(old names included, pointing at the current tag), or wildcard files that a prompt can draw a random tag from.")),
    h("div.stack.narrow",
      h("div.field", h("label.field-label", t("What to write")), kind), folder.element, fileField,
      h("div.field-row", h("div.field", h("label.field-label", { "data-tip": t("Leave out tags on fewer posts.") }, t("Tags on at least (posts)")), min),
        limitField),
      h("label.check", spaces, t(" Spaces instead of underscores")),
      h("fieldset.plain-fieldset", h("legend.field-label", t("Categories")),
        h("div.check-grid", cats.map(([name, box]) => h("label.check", { dataset: { cat: name } }, box, ` ${name}`)))),
      h("div.button-row.start", go)));
}
