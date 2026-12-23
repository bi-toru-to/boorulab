// The search, in layers of progressive disclosure:
//   1. the search bar: "+ Filter", the search text (booru syntax, tag autocomplete,
//      growing as it wraps), save, expand;
//   2. the Query panel: the quick bar (ratings, media, minimum score, sort) and the
//      chips -- one per understood term; a click opens its control, a tag dragged
//      onto another tag makes them alternatives (~a ~b);
//   3. "+ Filter": every registered filter by group, with its control;
//   4. the expanded search: all of it in one large dialog;
//   5. saved searches.
//
// Each piece is a component, `(app, offs) -> Element`: what it subscribes to is
// pushed onto `offs`, so the same piece can live in a panel and in a dialog and be
// let go of cleanly.

import { h, clear, num, short, debounce, fill } from "../core/dom.js";
import { openPopover, closePopover } from "../core/popover.js";
import { openDialog } from "../core/dialog.js";
import { hideTooltip } from "../core/tooltip.js";
import { createWidget, poolGuide } from "../core/widgets.js";
import { tokens } from "./query.js";
import { filtersPanel } from "./panels.js";
import { askSuggesters } from "./suggestions.js";

import { N_, t, tn } from "../core/i18n.js";
const SORT_LABELS = {
  score_desc: N_("Highest score"), score_asc: N_("Lowest score"),
  fav_count_desc: N_("Most favourites"), fav_count_asc: N_("Fewest favourites"),
  date_desc: N_("Newest"), date_asc: N_("Oldest"), id_desc: N_("Highest id"), id_asc: N_("Lowest id"),
  pool_order: N_("Pool order"), random: N_("Random"),
};
export const UNSORTED = N_("Unsorted (fastest)");
const UNSORTED_TIP = N_("In the order the database stores posts. That is roughly highest score first, since the " +
  "database is built sorted by score, but not exactly. It is the fastest order, so choose a sort when the order matters.");
const SCORE_STEPS = [null, 0, 10, 25, 50, 100, 250, 500, 1000, 2500];
const QUICK_MEDIA = ["image", "animation", "video"];

export function sortLabel(value) { return SORT_LABELS[value] ? t(SORT_LABELS[value]) : value.replace(/_/g, " "); }

/** A filter's catalogue entry by name. */
export function filterField(app, name) {
  return app.catalog?.filters.find((f) => f.name === name);
}

// -------------------------------------------------------------------- search text

function searchText(app, offs, { large = false } = {}) {
  const qc = app.qc;
  const input = h("textarea.search-input", {
    rows: 1, spellcheck: false, autocomplete: "off", wrap: "soft",
    placeholder: t("forest -night score:>=50 rating:general order:score"),
    "aria-label": t("Search"), role: "combobox", "aria-autocomplete": "list", "aria-expanded": "false",
    "data-tip": t("Search the way you would on a booru: tags, -tag to exclude, ~a ~b for either, " +
      "and metatags such as score:>=50, date:2020..2021, type:png, order:score. Press Enter to search " +
      "at once, or it searches when you pause."),
    "data-tip-kbd": large ? undefined : app.keysFor("search.focus")[0],
  });
  if (large) input.classList.add("large");
  const list = h("ul.suggestions", { role: "listbox", hidden: true });
  list.id = `suggestions-${Math.random().toString(36).slice(2, 8)}`;
  input.setAttribute("aria-controls", list.id);
  let items = [];
  let active = -1;
  let seq = 0;

  // As tall as its text: app.css makes a height of the lines counted here. They are counted
  // with no scrollbar, which would take a line's last word to the next, and at the width the
  // box has, which hiding the scrollbar would change.
  const grow = () => {
    const { width } = input.getBoundingClientRect();
    const counting = { flex: "none", width: `${width}px`, "overflow-y": "hidden", height: "0", "min-height": "0" }; // i18n: code
    for (const [name, value] of Object.entries(counting)) input.style.setProperty(name, value);
    const { lineHeight, paddingTop } = getComputedStyle(input);
    const lines = Math.round((input.scrollHeight - 2 * parseFloat(paddingTop)) / parseFloat(lineHeight));
    for (const name of Object.keys(counting)) input.style.removeProperty(name);
    input.style.setProperty("--lines", String(Math.max(1, lines || 1)));
  };

  const lastToken = () => {
    const caretEnd = input.selectionEnd ?? input.value.length;
    const match = input.value.slice(0, caretEnd).match(/(\S*)$/);
    const word = match ? match[1] : "";
    return { word, start: caretEnd - word.length, end: caretEnd };
  };
  const closeList = () => {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    active = -1;
  };
  const choose = (index) => {
    const item = items[index];
    if (!item) return;
    if (item.clear) {
      const db = currentDb();
      const before = recentOf(db);
      keepRecent([], db);
      closeList();
      app.toast(tn("Cleared {n} recent search.", "Cleared {n} recent searches.", before.length), "ok", {
        label: t("Undo"),
        undoes: true,
        // Searches made since come first, as the newest; the cleared ones follow, in order.
        run: () => {
          const now = recentOf(db);
          keepRecent([...now, ...before.filter((x) => !now.includes(x))], db);
        },
      });
      return;
    }
    if (item.recent) {
      input.value = item.name;
      closeList();
      grow();
      qc.setText(item.name, { now: true });
      return;
    }
    const { word, start, end } = lastToken();
    const prefix = word.match(/^[-~]?/)[0];
    const value = input.value;
    // A partial suggestion ("rating:") is typed on: no space, and its values follow.
    const gap = item.partial ? "" : " ";
    input.value = `${value.slice(0, start)}${prefix}${item.name}${gap}${value.slice(end).trimStart()}`;
    const caret = start + prefix.length + item.name.length + gap.length;
    input.setSelectionRange(caret, caret);
    closeList();
    grow();
    qc.setText(input.value);
    if (item.partial) suggest();
  };
  const highlight = (index) => {
    active = index;
    list.querySelectorAll("li").forEach((li, i) => li.setAttribute("aria-selected", String(i === index)));
    if (index >= 0) input.setAttribute("aria-activedescendant", `${list.id}-${index}`);
  };
  const show = (found) => {
    items = found;
    clear(list);
    if (!items.length) { closeList(); return; }
    items.forEach((item, i) => list.append(h("li.suggestion", {
      id: `${list.id}-${i}`, role: "option", "aria-selected": "false",
      dataset: { cat: item.recent ? "recent" : item.category || "other" },
      onpointerdown: (event) => { event.preventDefault(); choose(i); },
      "data-tip": item.help || undefined,
    }, item.clear ? h("span.suggestion-clear", item.name) : [h("span.cat-dot"), h("span.suggestion-name", item.label || item.name),
      h("span.suggestion-count", item.recent ? t("recent") : item.stands_for ? `→ ${item.stands_for}`
        : item.note ?? ((item.post_count ?? item.count) == null ? "" : short(item.post_count ?? item.count))),
      item.recent ? h("button.mini.suggestion-forget", { type: "button", "aria-label": t("Forget {search}", { search: item.name }),
        "data-tip": t("Forget this search"), onpointerdown: (event) => {
          event.preventDefault();
          event.stopPropagation();
          const db = currentDb();
          const before = recentOf(db);
          const at = before.indexOf(item.name);
          keepRecent(before.filter((x) => x !== item.name), db);
          app.toast(t("Forgot the search “{search}”.", { search: item.name }), "ok", {
            label: t("Undo"),
            undoes: true,
            run: () => {
              const now = recentOf(db);
              if (now.includes(item.name)) return;
              now.splice(Math.min(at, now.length), 0, item.name);
              keepRecent(now, db);
            },
          });
        } }, "×") : null])));
    list.hidden = false;
    hideTooltip();
    input.setAttribute("aria-expanded", "true");
    highlight(-1);
  };
  /** An empty box offers the last searches of this database, each to forget, and
   * a last line that forgets them all. */
  const currentDb = () => app.store.get("db") || "";
  const recentOf = (db = currentDb()) => [...(app.settings.recent_searches?.[db] || [])];
  const recent = () => {
    if (input.value.trim()) return;
    const kept = recentOf().map((name) => ({ name, recent: true }));
    show(kept.length ? [...kept, { name: t("Clear recent searches"), clear: true }] : []);
  };
  /** Keep ``next`` as a database's recent searches: this one's unless another is named, as
   * an Undo does when the database changed in between. */
  const keepRecent = (next, db = currentDb()) => {
    const all = app.settings.recent_searches || {};
    app.saveSettings({ recent_searches: { ...all, [db]: next } }).catch(() => {});
    if (document.activeElement === input) recent();
  };
  const suggest = debounce(async () => {
    const needle = lastToken().word.replace(/^[-~]/, "");
    if (!input.value.trim()) { recent(); return; }
    // A search term's values are offered as soon as its colon is typed; a character
    // beyond ASCII (猫) is a word already.
    if (needle.length < 2 && !needle.includes(":") && !/[^\x20-\x7e]/.test(needle)) { closeList(); return; }
    const mine = ++seq;
    const found = await askSuggesters(app, needle, 10);
    // A newer word asked for, a search started or the box left meanwhile: too late.
    if (mine !== seq || document.activeElement !== input) return;
    show(found);
  }, 140);
  /** No suggestions for what was typed before now: a search was started. */
  const stopSuggesting = () => {
    suggest.cancel();
    seq += 1;
    closeList();
  };

  input.addEventListener("input", () => { grow(); qc.setText(input.value); suggest(); });
  input.addEventListener("focus", recent);
  input.addEventListener("keydown", (event) => {
    if (!list.hidden && items.length) {
      if (event.key === "ArrowDown") { event.preventDefault(); highlight((active + 1) % items.length); return; }
      if (event.key === "ArrowUp") { event.preventDefault(); highlight((active - 1 + items.length) % items.length); return; }
      if ((event.key === "Enter" || event.key === "Tab") && active >= 0) { event.preventDefault(); choose(active); return; }
      if (event.key === "Escape") { event.preventDefault(); closeList(); return; }
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      stopSuggesting(); // typed fast, the word's suggestions are still on their way
      qc.setText(input.value, { now: true });
    }
  });
  input.addEventListener("blur", () => setTimeout(closeList, 120));
  const sync = (state) => { if (input.value !== state.text) { input.value = state.text; grow(); } };
  offs.push(app.store.on("text", sync));
  sync(app.store.state);
  const outside = (event) => { if (!list.hidden && !box.contains(event.target)) closeList(); };
  document.addEventListener("pointerdown", outside, true);
  offs.push(() => document.removeEventListener("pointerdown", outside, true));
  // Measured once it is laid out, and again whenever its width changes.
  let width = 0;
  const resize = new ResizeObserver(() => {
    if (input.offsetWidth !== width) { width = input.offsetWidth; grow(); }
  });
  resize.observe(input);
  offs.push(() => resize.disconnect());
  const box = h("div.search-box", input, list);
  return box;
}

function saveSearchButton(app) {
  const button = h("button.icon-button", {
    type: "button", "aria-label": t("Save this search"),
    "data-tip": t("Save this search under a name. Saved searches are kept beside this database."),
  }, "☆");
  button.addEventListener("click", () => saveSearchPrompt(app, button));
  return button;
}

export function saveSearchPrompt(app, anchor) {
  const name = h("input.input", { placeholder: t("Name"), "aria-label": t("Search name"), maxlength: 120 });
  const form = h("form.stack", {
    onsubmit: async (event) => {
      event.preventDefault();
      if (!name.value.trim()) return;
      try {
        await app.api.op("search_save", { db: app.store.get("db"), name: name.value.trim(),
          query: app.store.get("query"), text: app.store.get("text") });
        closePopover();
        app.toast(t("Saved the search as “{name}”.", { name: name.value.trim() }), "ok");
        app.emit("searches-changed");
      } catch (err) { app.toast(err.message, "error"); }
    },
  }, h("label.field-label", t("Save this search as")), name,
  h("button.button.primary", { type: "submit" }, t("Save search")));
  openPopover(anchor, form, { label: t("Save search"), width: "260px" });
}

/** The search bar of the Workbench's toolbar. */
export function searchBar(app, offs) {
  const expand = h("button.icon-button", { type: "button", "aria-label": t("Expand the search"),
    "data-tip": t("Open the whole search in a large window: the text, the chips, the quick " +
      "filters and every filter."), "data-tip-kbd": app.keysFor("search.expand")[0], onclick: () => openSearchEditor(app) }, "⤢");
  return h("div.search-bar", addFilterButton(app), searchText(app, offs), saveSearchButton(app), expand);
}

// ---------------------------------------------------------------------- quick bar

function toggleGroup(label, tipKey, options, isOn, onToggle) {
  return h("div.quick-group", { role: "group", "aria-label": label },
    h("span.quick-label", { "data-tip-key": tipKey }, label),
    h("div.choices", options.map((option) => h("button.choice", {
      type: "button", "aria-pressed": String(isOn(option.value)),
      "data-tip": option.tip, onclick: () => onToggle(option.value),
    }, option.label))));
}

function quickBar(app, offs) {
  const qc = app.qc;
  const bar = h("div.quick-bar", { role: "toolbar", "aria-label": t("Quick filters"), "aria-orientation": "vertical" });
  const render = () => {
    const catalog = app.catalog;
    if (!catalog) return;
    const query = app.store.get("query") || {};
    clear(bar);
    const ratingNames = catalog.site.ratings.map((r) => r.name);
    const ratings = new Set((query.ratings || []).map((r) => {
      const hit = catalog.site.ratings.find((x) => x.code === r || x.name === r);
      return hit ? hit.name : r;
    }));
    bar.append(toggleGroup(t("Rating"), "filter:ratings",
      catalog.site.ratings.map((r) => ({ value: r.name, label: r.name,
        tip: t("Show {rating} posts. With none chosen, every rating shows.", { rating: r.name }) })),
      (name) => ratings.has(name),
      (name) => {
        if (ratings.has(name)) ratings.delete(name); else ratings.add(name);
        const all = ratingNames.every((n) => ratings.has(n));
        qc.update({ ratings: all || !ratings.size ? null : ratingNames.filter((n) => ratings.has(n)) });
      }));
    const media = new Set(query.media || []);
    bar.append(toggleGroup(t("Media"), "filter:media",
      QUICK_MEDIA.map((m) => ({ value: m, label: m, tip: t("Show {media} posts. With none chosen, every kind shows.", { media: m }) })),
      (m) => media.has(m),
      (m) => {
        if (media.has(m)) media.delete(m); else media.add(m);
        qc.update({ media: media.size ? [...media] : null });
      }));

    const current = query.min_score ?? null;
    const index = Math.max(0, SCORE_STEPS.findIndex((s) => s === current));
    const label = h("span.quick-value");
    const showScore = (v) => { label.textContent = v === null ? t("any") : `≥ ${num(v)}`; };
    showScore(SCORE_STEPS[index]);
    const range = h("input.range", { type: "range", min: 0, max: SCORE_STEPS.length - 1, step: 1,
      value: SCORE_STEPS.includes(current) ? index : 0, "aria-label": t("Minimum score") });
    range.addEventListener("input", () => showScore(SCORE_STEPS[+range.value]));
    range.addEventListener("change", () => qc.update({ min_score: SCORE_STEPS[+range.value] }));
    bar.append(h("div.quick-group", h("span.quick-label", { "data-tip-key": "filter:min_score" }, t("Score")),
      h("div.slider", range, label)));

    const sort = h("select.select", { "aria-label": t("Sort"), "data-tip-key": "query:sort_by" },
      h("option", { value: "", "data-tip": t(UNSORTED_TIP) }, t(UNSORTED)),
      catalog.sorts.map((s) => h("option", { value: s.value, selected: query.sort_by === s.value },
        sortLabel(s.value))));
    sort.addEventListener("change", () => qc.update({ sort_by: sort.value || null }));
    bar.append(h("div.quick-group", h("span.quick-label", { "data-tip-key": "query:sort_by" }, t("Sort")), sort));
  };
  offs.push(app.store.on(["catalog", "query"], render));
  render();
  return bar;
}

// ---------------------------------------------------------------------- + Filter

export function fieldEditor(app, field) {
  const query = app.store.get("query") || {};
  const control = createWidget(app, field, query[field.name], (value) => app.qc.update({ [field.name]: value }));
  return h("div.field", h("label.field-label", { "data-tip-key": `filter:${field.name}` },
    field.label, field.unit ? h("span.unit", ` (${field.unit})`) : null),
  control, field.help ? h("p.field-help", field.help) : null);
}

function shaperEditor(app, shaper) {
  const values = {};
  const fields = shaper.fields.map((f) => {
    values[f.name] = f.default;
    return h("div.field", h("label.field-label", f.label),
      createWidget(app, f, f.default, (v) => { values[f.name] = v; }),
      f.help ? h("p.field-help", f.help) : null);
  });
  return h("form.stack", {
    onsubmit: (event) => {
      event.preventDefault();
      const op = { op: shaper.name };
      for (const [k, v] of Object.entries(values)) if (v !== null && v !== undefined) op[k] = v;
      app.qc.update({ shape: [...(app.store.get("query").shape || []), op] });
      closePopover();
    },
  }, h("p.field-help", shaper.help), fields,
  h("button.button.primary", { type: "submit" }, t("Add: {what}", { what: shaper.label })));
}

export function openFilterMenu(app, anchor) {
  const catalog = app.catalog;
  const find = h("input.input", { type: "search", placeholder: t("Find a filter"), "aria-label": t("Find a filter") });
  const listBox = h("div.menu-list");
  const pick = (content, label) => {
    const back = h("button.link-button", { type: "button", onclick: () => draw() }, t("‹ All filters"));
    fill(listBox, back, h("h3.menu-heading", label), content);
    listBox.querySelector("input, select, button.choice, .segment")?.focus(); // i18n: code
  };
  const draw = () => {
    const needle = find.value.trim().toLowerCase();
    clear(listBox);
    const matches = (text) => !needle || text.toLowerCase().includes(needle);
    for (const group of catalog.groups) {
      const fields = catalog.filters.filter((f) => f.group === group.key && matches(`${f.label} ${f.name} ${f.help}`));
      if (!fields.length) continue;
      listBox.append(h("h3.menu-heading", group.label));
      for (const f of fields) {
        listBox.append(h("button.menu-item", { type: "button", "data-tip-key": `filter:${f.name}`,
          onclick: () => {
            if (f.name === "require" || f.name === "exclude") { closePopover(); app.emit("focus-search"); return; }
            pick(fieldEditor(app, f), f.label);
          } }, f.label));
      }
    }
    const shapers = catalog.shapers.filter((s) => matches(`${s.label} ${s.name} ${s.help}`));
    if (shapers.length) {
      listBox.append(h("h3.menu-heading", t("Selection")));
      for (const s of shapers) {
        listBox.append(h("button.menu-item", { type: "button", "data-tip": s.help,
          onclick: () => pick(shaperEditor(app, s), s.label) }, s.label));
      }
    }
    if (!listBox.childElementCount) listBox.append(h("p.empty", t("No filter matches that.")));
  };
  find.addEventListener("input", draw);
  draw();
  openPopover(anchor, h("div.add-filter-menu", find, listBox), { label: t("Add a filter"), width: "320px" });
}

function addFilterButton(app) {
  const button = h("button.button.add-filter", { type: "button", "aria-haspopup": "dialog",
    "data-tip": t("Add any filter: every one the database knows, by group, extensions' included."),
    "data-tip-kbd": app.keysFor("search.add-filter")[0] }, t("+ Filter"));
  button.addEventListener("click", () => openFilterMenu(app, button));
  return button;
}

// --------------------------------------------------------------------------- chips

function chipTip(app, term) {
  if (term.kind === "meta" || term.kind === "order") {
    return app.catalog?.metatags.find((m) => m.name === term.key)?.help || "";
  }
  if (term.kind === "filter") return app.tip(`filter:${term.key}`) || "";
  if (term.kind === "shape") return app.catalog?.shapers.find((s) => s.name === term.key)?.help || "";
  const mode = { tag: t("Required"), any: t("One of the ~ tags is required"), exclude: t("Excluded") }[term.kind];
  return t("{mode}: {term}. Click or right-click to change. Drag onto another tag to make them alternatives.",
    { mode, term: term.label });
}

export function tagModes(term) {
  const bare = term.label;
  return [["tag", t("Required"), bare], ["any", t("One of"), `~${bare}`], ["exclude", t("Excluded"), `-${bare}`]];
}

function tagEditor(app, term) {
  const group = h("div.segmented", { role: "radiogroup", "aria-label": t("How this tag counts") },
    tagModes(term).map(([kind, label, text]) => h("button.segment", {
      type: "button", role: "radio", "aria-checked": String(term.kind === kind),
      onclick: () => { closePopover(); app.qc.replaceTerm(term.text, text); },
    }, label)));
  return h("div.stack", h("p.chip-title", term.label), group,
    h("button.button", { type: "button", onclick: () => { closePopover(); app.qc.replaceTerm(term.text, ""); } }, t("Remove")));
}

function termEditor(app, term) {
  if (term.kind === "order") {
    const query = app.store.get("query");
    const sort = h("select.select", { "aria-label": t("Sort") },
      app.catalog.sorts.map((s) => h("option", { value: s.value, selected: query.sort_by === s.value }, sortLabel(s.value))));
    sort.addEventListener("change", () => app.qc.update({ sort_by: sort.value }));
    return h("div.stack", h("label.field-label", t("Sort")), sort);
  }
  const fields = term.fields.map((name) => filterField(app, name)).filter(Boolean);
  const raw = h("input.input.syntax", { value: term.text, "aria-label": t("Term as text"), spellcheck: false });
  raw.addEventListener("change", () => { closePopover(); app.qc.replaceTerm(term.text, raw.value.trim()); });
  return h("div.stack", fields.map((f) => fieldEditor(app, f)),
    h("div.field", h("label.field-label", t("As search text")), raw),
    h("button.button", { type: "button", onclick: () => { closePopover(); app.qc.replaceTerm(term.text, ""); } }, t("Remove")));
}

export function openChipEditor(app, term, anchor) {
  const isTag = ["tag", "any", "exclude"].includes(term.kind);
  openPopover(anchor, isTag ? tagEditor(app, term) : termEditor(app, term),
    { label: term.label, width: isTag ? "240px" : "300px" });
}

/** "Always leave out", beside the terms it joins: what it leaves out, and a click
 * that switches it off or on again (Settings > Always leave out holds the text). */
function leaveOutChip(app) {
  const settings = app.settings || {};
  const site = app.catalog?.site?.name;
  const text = [settings.leave_out?.["*"], settings.leave_out?.[site]].filter(Boolean).join(" ");
  if (!text) return null;
  const on = settings.leave_out_on !== false;
  const flip = async () => {
    await app.saveSettings({ leave_out_on: !on }).catch(() => {});
    app.qc.rereadAll();
  };
  return h("div.chip.leave-out", { role: "listitem", dataset: { kind: "exclude", off: on ? undefined : "" } },
    h("button.chip-label", { type: "button", onclick: flip, "data-tip": on
      ? t("Every search leaves this out (Settings › Always leave out). Click to stop leaving it out of every search, until you click again.")
      : t("Every search leaves this out (Settings › Always leave out). Click to leave it out again.") },
    on ? t("Leaving out {text}", { text }) : t("Not leaving out {text}", { text })));
}

function chips(app, offs) {
  const row = h("div.chips", { role: "list", "aria-label": t("Search terms") });
  let dragged = null;
  const render = () => {
    clear(row);
    const terms = app.store.get("terms") || [];
    const problems = (app.store.get("problems") || []).filter((p) => p.severity !== "info");
    const leaving = leaveOutChip(app);
    if (!terms.length && !problems.length) {
      row.append(h("p.muted.chips-empty", t("Terms you search for appear here.")));
    }
    if (leaving) row.append(leaving);
    terms.forEach((term, index) => {
      const isTag = ["tag", "any", "exclude"].includes(term.kind);
      const chip = h("div.chip", { role: "listitem", draggable: isTag ? "true" : undefined,
        dataset: { kind: term.kind, context: "chip", index: String(index) } });
      const label = h("button.chip-label", { type: "button", "data-tip": chipTip(app, term), "aria-haspopup": "dialog",
        onclick: () => openChipEditor(app, term, label) },
      term.kind === "exclude" ? "−" : term.kind === "any" ? "~" : "", term.label);
      chip.append(label, h("button.chip-remove", { type: "button", "aria-label": t("Remove {term}", { term: term.label }),
        onclick: () => app.qc.replaceTerm(term.text, "") }, "×"));
      if (isTag) {
        chip.addEventListener("dragstart", (event) => {
          dragged = term;
          event.dataTransfer.setData("text/plain", term.text);
          event.dataTransfer.effectAllowed = "move";
        });
        chip.addEventListener("dragover", (event) => {
          if (dragged && dragged !== term) { event.preventDefault(); chip.classList.add("drop"); }
        });
        chip.addEventListener("dragleave", () => chip.classList.remove("drop"));
        chip.addEventListener("drop", (event) => {
          event.preventDefault();
          chip.classList.remove("drop");
          if (!dragged || dragged === term) return;
          const parts = tokens(app.store.get("text")).map((part) => {
            if (part === dragged.text) return `~${dragged.label}`;
            if (part === term.text) return `~${term.label}`;
            return part;
          });
          dragged = null;
          app.qc.setText(parts.join(" "), { now: true });
        });
        chip.addEventListener("dragend", () => { dragged = null; });
      }
      row.append(chip);
    });
    for (const problem of problems) {
      row.append(h("div.chip.problem", { role: "listitem", dataset: { kind: "problem" } },
        h("span.chip-label", { tabindex: 0, "data-tip": problem.message }, problem.term || "?"),
        problem.term ? h("button.chip-remove", { type: "button", "aria-label": t("Remove {term}", { term: problem.term }),
          onclick: () => app.qc.replaceTerm(problem.term, "") }, "×") : null));
    }
  };
  offs.push(app.store.on(["terms", "problems", "settings"], render));
  render();
  return row;
}

/** The Query panel: quick filters, then the chips. */
export function queryPanel(container, app) {
  const offs = [];
  container.append(h("div.query-panel", quickBar(app, offs), h("h3.section-title", t("Terms")), chips(app, offs)));
  return { destroy() { offs.forEach((off) => off()); } };
}

/** How a search is written, in groups: what the guide in the expanded search and
 * Help's search syntax both show. */
export const SYNTAX_GUIDE = [
  [N_("Combining tags"), [
    ["forest river", N_("both: posts tagged forest and river (and)")], // i18n: code
    ["~cat ~dog", N_("either: posts tagged cat or dog, or both (or)")], // i18n: code
    ["-night", N_("not: leave out posts tagged night (not)")],
    ["forest ~cat ~dog -night", N_("forest, and cat or dog, but not night")], // i18n: code
    ['require:"a, b | c"', N_("groups: (a and b) or c; a comma means and, | means or")], // i18n: code
    ['exclude:"a, b"', N_("leave out posts tagged both a and b")], // i18n: code
  ]],
  [N_("Wildcards"), [
    ["fox*", N_("any tag starting with fox")],
    ["*fox", N_("any tag ending with fox")],
    ["*fox*", N_("any tag containing fox")],
    ["f?x", N_("? stands for exactly one character")],
  ]],
  [N_("Values"), [
    ["score:>=50", N_("ranges: >=, <=, >, <, 10..100, or one value")],
    ['name:"a value"', N_("quotes keep spaces in a value")], // i18n: code
    ["min_up_ratio:0.9", N_("any filter, by its own name")],
  ]],
];

/** How pools are searched: shown only for a database that has them. */
const POOL_GUIDE = [
  ["pool:123", N_("the posts of a pool, by id or name (e.g. pool:cat_comic)")],
  ["pool:a,b", N_("posts in either pool")],
  ["pool:a pool:b", N_("posts in both")], // i18n: code
  ["pool:a -pool:b", N_("posts in a but not in b")], // i18n: code
  ["pool:123 order:pool", N_("in page order, pool by pool")], // i18n: code
  ['in_pool:"categories=series; min_post_count=10"', // i18n: code
    N_("posts in any pool matching a pool search: what one can say is below, and in the Filters panel under Pools")],
];

function guideRows(rows) {
  return rows.map(([code, what]) => h("tr", h("td", h("code", code)), h("td", t(what))));
}

/** The syntax guide: combining tags, wildcards, values, then every metatag. */
export function syntaxGuide(app) {
  return h("div.syntax-guide",
    SYNTAX_GUIDE.map(([title, rows]) => [h("h4.guide-title", t(title)), h("table.table", h("tbody", guideRows(rows)))]),
    h("h4.guide-title", t("Metatags")),
    h("table.table", h("tbody", (app.catalog?.metatags || []).map((m) => h("tr",
      h("td", h("code", `${m.name}:`), m.aliases.length ? h("span.muted", ` (${m.aliases.join(", ")})`) : null),
      h("td", m.help))))),
    // Not every site has pools, and a database built without them cannot search them.
    app.catalog?.has_pools ? [h("h4.guide-title", t("Pools")), h("table.table", h("tbody", guideRows(POOL_GUIDE))),
      poolGuide(app.catalog.pool_filters || [])] : null);
}

/** The expanded search: everything about the query in one large window. */
export function openSearchEditor(app) {
  const offs = [];
  const filters = h("div.editor-filters");
  const panel = filtersPanel(filters, app);
  panel.show?.();
  openDialog({
    title: t("Search"), size: "l",
    body: h("div.search-editor",
      h("div.editor-main", searchText(app, offs, { large: true }),
        h("h3.section-title", t("Terms")), chips(app, offs), quickBar(app, offs),
        h("h3.section-title", t("Writing a search")), syntaxGuide(app)),
      filters),
    onClose: () => { offs.forEach((off) => off()); panel.destroy?.(); },
  });
}
