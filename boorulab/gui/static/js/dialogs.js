// The app's dialogs that are not about one search: Settings (with the Extensions
// page), and Help's search syntax and About (keyboard shortcuts: keyboard.js). Settings and help are
// built from what is registered, so an extension's settings, metatags and shortcuts
// appear in them too.

import { h, bytes, fill, debounce } from "./core/dom.js";
import { openDialog } from "./core/dialog.js";
import { words } from "./core/form.js";
import { N_, t, tn } from "./core/i18n.js";
import { syntaxGuide } from "./workbench/search.js";
import { DEFAULT_TILE_LABELS, offeredLabels, toggleTileLabel } from "./workbench/tile_labels.js";

/**
 * Settings, as a desktop app's preferences: sections down the side. `section` opens
 * one ("extensions" for the Extensions page). Registered settings land in their
 * `section` (by default "display") -- one of these, or a section of its own, named by
 * the setting's `sectionLabel` -- so an extension's settings appear here too.
 */
export function openSettings(app, section = "general") {
  // The sections that place their registered settings themselves; the rest get them last.
  const placing = new Set(["display", "performance"]);
  const sections = [
    ["general", t("General"), generalSection],
    ["display", t("Display and searching"), (a) => h("div.stack", tileLabelsField(a), settingsSection(a, "display"))],
    ["aliases", t("Search aliases"), aliasesSection],
    ["leave-out", t("Always leave out"), leaveOutSection],
    ["performance", t("Memory and speed"), performanceSection],
    ["storage", t("Storage"), storageSection],
    ["extensions", t("Extensions"), extensionsSection],
  ];
  const known = new Set(sections.map(([id]) => id));
  for (const s of app.sorted("settings")) {
    const id = s.section || "display";
    if (known.has(id)) continue;
    known.add(id);
    sections.splice(sections.length - 1, 0, [id, s.sectionLabel || words(id), (a) => settingsSection(a, id)]);
    placing.add(id);
  }
  const body = h("div.settings-page");
  const nav = h("nav.settings-nav", { "aria-label": t("Settings sections") });
  const show = (id) => {
    const [key, label, render] = sections.find(([k]) => k === id) || sections[0];
    nav.querySelectorAll("button").forEach((b) => b.setAttribute("aria-current", String(b.dataset.section === key)));
    fill(body, h("h3.section-title", label), render(app), placing.has(key) ? null : settingsSection(app, key));
  };
  nav.append(...sections.map(([id, label]) => h("button.settings-tab", { type: "button", dataset: { section: id },
    onclick: () => show(id) }, label)));
  openDialog({ title: t("Settings"), id: "settings", size: "m", width: 860,
    body: h("div.settings-room", h("div.settings", nav, body)) });
  show(section);
  nav.querySelector('[aria-current="true"]')?.focus({ preventScroll: true });
}

function field(label, control, help, tip, after = null) {
  return h("div.field", h("label.field-label", { "data-tip": tip }, label), control, help ? h("p.field-help", help) : null,
    after);
}

function generalSection(app) {
  const settings = app.settings;
  const theme = h("select.select", { "aria-label": t("Theme") },
    h("option", { value: "system", selected: settings.theme === "system" }, t("Follow the system")),
    app.themeList().map((theme) => h("option", { value: theme.id, selected: settings.theme === theme.id }, theme.label)));
  theme.addEventListener("change", () => app.saveSettings({ theme: theme.value }));

  const saved = app.store.get("savedSearches") || [];
  const openWith = h("select.select", { "aria-label": t("Open the Workbench with") },
    h("option", { value: "none", selected: settings.open_with === "none" }, t("Nothing: wait for a search")),
    h("option", { value: "last", selected: settings.open_with === "last" }, t("The last search")),
    saved.map((s) => h("option", { value: `saved:${s.name}`, selected: settings.open_with === `saved:${s.name}` },
      t("The saved search “{name}”", { name: s.name }))));
  openWith.addEventListener("change", () => app.saveSettings({ open_with: openWith.value,
    last_search: app.store.get("text") || "" }));

  const enlarge = h("select.select", { "aria-label": t("Enlarging a post shows") },
    [["thumbnail", t("The thumbnail, scaled up: nothing more is fetched, and videos and animations do not play")],
      ["sample", t("The site's sample size (smaller, quicker)")],
      ["original", t("The original file (largest, slowest)")]].map(([value, label]) =>
      h("option", { value, selected: (settings.enlarge_with || "sample") === value }, label)));
  enlarge.addEventListener("change", () => app.saveSettings({ enlarge_with: enlarge.value }));

  const themesFolder = h("button.button", { type: "button", "data-tip": t("Where your own themes go: a CSS file here " +
      "appears in the list when the app starts again."),
    onclick: () => app.api.op("reveal", { folder: "themes" }).catch((err) => app.toast(err.message, "error")) },
  t("Open the themes folder"));

  return h("div.stack",
    languageField(app),
    field(t("Theme"), h("div.stack", theme, h("div.button-row.start", themesFolder)),
      t("Themes are CSS files of colour, size and icon tokens (see the built-in ones): add your own to the themes folder.")),
    field(t("Open with"), openWith, null, t("What the Workbench shows when the app opens. A link with a search in it always opens that search.")),
    field(t("Enlarging a post shows"), enlarge, null, t("A sample zoomed past its own pixels fetches the original.")));
}

/** The app's language: the system's, or one there is a file of -- built in, an
 * extension's, or the user's own in the config folder's locales. Changing it reloads. */
function languageField(app) {
  const chosen = app.settings.language || "system";
  const select = h("select.select", { "aria-label": t("Language") },
    h("option", { value: "system", selected: chosen === "system" }, t("Follow the system")));
  const note = h("p.field-help");
  const describe = (lang) => {
    const parts = [lang.code === "en" ? null : t("{share} translated", { share: `${Math.round(lang.coverage * 100)}%` }),
      lang.machine ? t("by a program, not yet read by a person") : null].filter(Boolean);
    const name = lang.name === lang.english ? lang.name : `${lang.name} — ${lang.english}`;
    return parts.length ? `${name} (${parts.join(", ")})` : name;
  };
  app.api.op("languages").then((list) => {
    for (const lang of list) select.append(h("option", { value: lang.code, selected: chosen === lang.code }, describe(lang)));
    const machine = list.find((x) => x.code === document.documentElement.lang && x.machine);
    note.textContent = machine ? t("This language was translated by a program. Corrections are welcome: a file of the " +
      "same name in your languages folder overrides any of its texts.") : "";
  }, (err) => app.toast(err.message, "error"));
  select.addEventListener("change", async () => {
    try { await app.saveSettings({ language: select.value }); } catch { return; }
    location.reload();
  });
  const folder = h("button.button", { type: "button", "data-tip": t("Where your own languages go: a file such as " +
      "ko.json adds a language, and one named like a built-in one corrects its texts. `boorulab locale new` starts one."),
    onclick: () => app.api.op("reveal", { folder: "locales" }).catch((err) => app.toast(err.message, "error")) },
  t("Open the languages folder"));
  return field(t("Language"), h("div.stack", select, h("div.button-row.start", folder)), null, null, note);
}

/** A registered setting's control, by its `type`: range (a slider), bool, select
 * (`choices`, values or [value, label] pairs), number, text, or custom (`render(app)`
 * gives the whole field). Saved as the user changes it. */
export function settingField(app, s) {
  const value = app.settings[s.id] ?? s.default;
  const save = (v) => app.saveSettings({ [s.id]: v }).catch((err) => app.toast(err.message, "error"));
  const help = (s.help || "") + (s.restart ? t(" Applies when the app starts again.") : "");
  const type = s.type || "range";
  if (type === "custom") return s.render(app);
  if (type === "bool") {
    const box = h("input", { type: "checkbox", checked: !!value });
    box.addEventListener("change", () => save(box.checked));
    return h("div.field", h("label.check", { "data-tip": help || undefined }, box, ` ${s.label}`));
  }
  if (type === "select") {
    const pairs = (s.choices || []).map((c) => (Array.isArray(c) ? c : [c, String(c)]));
    const select = h("select.select", { "aria-label": s.label },
      pairs.map(([v, label]) => h("option", { value: String(v), selected: String(v) === String(value) }, label)));
    select.addEventListener("change", () => save(pairs.find(([v]) => String(v) === select.value)?.[0]));
    return field(s.label, select, help);
  }
  if (type === "number" || type === "text") {
    const numeric = type === "number";
    const input = h("input.input", { type: numeric ? "number" : "text", value: value ?? "", min: s.min, max: s.max,
      step: s.step, "aria-label": s.label, spellcheck: false });
    input.addEventListener("change", () => save(numeric ? (input.value === "" ? null : Number(input.value)) : input.value));
    return field(s.label, input, help);
  }
  const unit = s.unit ? ` ${s.unit}` : "";
  const out = h("output", `${value}${unit}`);
  const input = h("input.range", { type: "range", min: s.min, max: s.max, step: s.step, value, "aria-label": s.label });
  input.addEventListener("input", () => { out.textContent = `${input.value}${unit}`; });
  input.addEventListener("change", () => save(Number(input.value)));
  return field(s.label, h("span.slider", input, out), help);
}

/** What each thumbnail shows of its post, and whether with icons and rating colours --
 * the same choices as View → Thumbnail labels. */
function tileLabelsField(app) {
  const check = (label, on, tip, change) => {
    const box = h("input", { type: "checkbox", checked: on });
    box.addEventListener("change", () => change(box.checked));
    return h("label.check", { "data-tip": tip }, box, ` ${label}`);
  };
  const chosen = app.settings.tile_labels ?? DEFAULT_TILE_LABELS;
  return field(t("Thumbnail labels"), h("div.stack",
    h("div.check-grid", offeredLabels(app).map((l) =>
      check(l.label, chosen.includes(l.id), l.help, (on) => toggleTileLabel(app, l.id, on)))),
    h("div.check-grid",
      check(t("Icons"), app.settings.tile_label_icons !== false, t("e.g. ▲ before a score, ★ before favourites."),
        (on) => app.saveSettings({ tile_label_icons: on })),
      check(t("Rating colours"), app.settings.tile_label_colors !== false,
        t("A rating's letter on a colour by what it means, e.g. a red E for explicit."),
        (on) => app.saveSettings({ tile_label_colors: on })))),
  t("The icons and colours are the theme's: a theme sets --icon-score, --rating-explicit and the like."));
}

/** The registered settings of one section; nothing when it has none. */
function settingsSection(app, section) {
  const shown = app.sorted("settings").filter((s) => (s.section || "display") === section);
  return shown.length ? h("div.stack", shown.map((s) => settingField(app, s))) : null;
}

/** "Always leave out": what every search leaves out -- for every site, and for each
 * site -- and its switch, which the chip beside the search also flips. */
function leaveOutSection(app) {
  const kept = { ...(app.settings.leave_out || {}) };
  const status = h("p.field-help", { "aria-live": "polite" });
  const reread = () => app.qc?.rereadAll();
  const on = h("input", { type: "checkbox", checked: app.settings.leave_out_on !== false });
  on.addEventListener("change", async () => {
    await app.saveSettings({ leave_out_on: on.checked }).catch(() => {});
    reread();
  });
  const save = debounce(async () => {
    try {
      await app.saveSettings({ leave_out: kept });
      status.textContent = t("Saved. The search is read again.");
      reread();
    } catch (err) { status.textContent = err.message; }
  }, 600);
  const row = (scope, label) => {
    const input = h("input.input", { value: kept[scope] || "", placeholder: t("-myblacklist -type:swf -rating:e"),
      "aria-label": t("Leave out, {scope}", { scope: label }), spellcheck: false });
    input.addEventListener("input", () => {
      if (input.value.trim()) kept[scope] = input.value.trim(); else delete kept[scope];
      save();
    });
    return field(label, input);
  };
  const sites = h("div.stack");
  app.api.op("sites").then((found) => fill(sites, found.map((s) => row(s.name, s.title || s.name))))
    .catch((err) => fill(sites, h("p.error", err.message)));
  return h("div.stack",
    h("p.field-help", t("What no search should show you, written as exclusions: tags, file types, ratings or " +
      "post lists, e.g. -tag1 -tag2 -type:swf -rating:e -list:seen. Every search leaves it out (yours, a " +
      "collection's or an agent's), and the chip beside the search says so and switches it off for now. A tag " +
      "you search for by name is still found, and the search says why.")),
    h("p.field-help", t("To keep a long blacklist in one place, make it an alias. In Search aliases, add one " +
      "(e.g. myblacklist, standing for tag1 tag2 tag3), then write -myblacklist here. Editing the alias " +
      "changes what every search leaves out.")),
    h("div.button-row.start", h("button.button", { type: "button", onclick: (event) =>
      event.target.closest(".settings")?.querySelector('[data-section="aliases"]')?.click() }, t("Make an alias…"))),
    h("label.check", on, t(" Leave it out of every search")),
    row("*", t("Every site")), sites, status);
}

/** Search aliases: words, or metatag values, standing for search text. Each site has
 * its own -- from its file, and from its ratings' meanings -- and yours come after,
 * for every site or one, and win. */
function aliasesSection(app) {
  const rows = Object.entries(app.settings.search_aliases || {}).flatMap(([scope, words]) =>
    Object.entries(words).map(([word, text]) => ({ scope, word, text })));
  const status = h("p.field-help", { "aria-live": "polite" });
  const body = h("tbody");
  const sitesBox = h("div.stack.site-aliases", h("p.muted", t("Reading the sites…")));
  let sites = [];
  const reread = () => app.qc?.reread();
  const save = debounce(async () => {
    const out = {};
    for (const r of rows) {
      if (r.word.trim() && r.text.trim()) (out[r.scope] ||= {})[r.word.trim().toLowerCase()] = r.text.trim();
    }
    try {
      await app.saveSettings({ search_aliases: out });
      status.textContent = t("Saved. The search is read again.");
      reread();
    } catch (err) { status.textContent = err.message; }
  }, 600);
  const draw = () => fill(body, rows.length ? rows.map((r) => {
    const scope = h("select.select", { "aria-label": t("For which site") },
      h("option", { value: "*", selected: r.scope === "*" }, t("Every site")),
      [...new Set([...sites.map((s) => s.name), r.scope].filter((s) => s && s !== "*"))].map((s) =>
        h("option", { value: s, selected: r.scope === s }, s)));
    scope.addEventListener("change", () => { r.scope = scope.value; save(); });
    const word = h("input.input", { value: r.word, placeholder: "sfw", "aria-label": t("Alias"), spellcheck: false });
    const removeLabel = () => (r.word.trim() ? t("Remove {word}", { word: r.word.trim() }) : t("Remove this alias"));
    // Removing is undone from the toast it leaves: an alias can stand for a long blacklist.
    const remove = h("button.mini", { type: "button", "aria-label": removeLabel(), onclick: () => {
      const at = rows.indexOf(r);
      rows.splice(at, 1);
      draw();
      save();
      if (!r.word.trim() && !r.text.trim()) return;
      app.toast(r.word.trim() ? t("Removed the alias “{word}”.", { word: r.word.trim() }) : t("Removed an alias."), "ok",
        { label: t("Undo"), undoes: true, run: () => {
          rows.splice(Math.min(at, rows.length), 0, r);
          draw();
          save();
        } });
    } }, "×");
    word.addEventListener("input", () => { r.word = word.value; remove.setAttribute("aria-label", removeLabel()); save(); });
    // A text box that grows: a set of tags -- a blacklist, say -- can run long.
    const text = h("textarea.input.alias-text", { rows: 1, placeholder: "rating:general", "aria-label": t("Stands for"),
      spellcheck: false });
    text.value = r.text;
    const grow = () => { text.style.height = "auto"; text.style.height = `${text.scrollHeight + 2}px`; };
    text.addEventListener("input", () => { r.text = text.value; grow(); save(); });
    requestAnimationFrame(grow);
    return h("tr", h("td", scope), h("td", word), h("td", text), h("td", remove));
  }) : h("tr", h("td.muted", { colSpan: 4 }, t("None yet."))));

  // Each site's own, one by one: switched off by name, kept in the settings.
  const off = structuredClone(app.settings.site_aliases_off || {});
  const drawSites = () => fill(sitesBox, sites.filter((s) => s.aliases?.length).map((s) => h("div.site-alias-group",
    h("p.site-alias-head", h("strong", s.title || s.name),
      h("span.muted", s.file ? t(" (from {file})", { file: s.file }) : t(" (built in)"))),
    h("ul.plain", s.aliases.map((a) => {
      const box = h("input", { type: "checkbox", checked: !(off[s.name] || []).includes(a.key) });
      box.addEventListener("change", async () => {
        const kept = new Set(off[s.name] || []);
        if (box.checked) kept.delete(a.key); else kept.add(a.key);
        off[s.name] = [...kept];
        if (!off[s.name].length) delete off[s.name];
        await app.saveSettings({ site_aliases_off: off }).catch(() => {});
        reread();
      });
      return h("li", h("label.check", box, h("span", h("code", a.key), t(" stands for "), h("code", a.text),
        h("span.muted", a.from === "ratings" ? t(" (from its ratings' meanings)") : t(" (declared in its file)")))));
    })))));
  app.api.op("sites").then((found) => { sites = found; draw(); drawSites(); })
    .catch((err) => fill(sitesBox, h("p.error", err.message)));
  draw();

  const mine = h("input", { type: "checkbox", checked: app.settings.search_aliases_on !== false });
  mine.addEventListener("change", async () => {
    await app.saveSettings({ search_aliases_on: mine.checked }).catch(() => {});
    reread();
  });
  const theirs = h("input", { type: "checkbox", checked: app.settings.site_aliases_on !== false });
  theirs.addEventListener("change", async () => {
    await app.saveSettings({ site_aliases_on: theirs.checked }).catch(() => {});
    reread();
  });
  return h("div.stack",
    h("p.field-help", t("An alias is a word (e.g. sfw) or a metatag value (e.g. rating:general) that stands for " +
      "search text, and it is read before the search. A word can stand for a set of tags. If myblacklist stands " +
      "for tag1 tag2 tag3, then -myblacklist leaves out every one of them and ~myblacklist takes any of them. A " +
      "metatag value is read inside a list too (e.g. rating:general,questionable). An alias's own text is not " +
      "read for aliases again, so a word may stand for itself and more. Copy search as… shows the search as it " +
      "was read.")),
    h("h4.subsection-title", t("Yours")),
    h("label.check", mine, t(" Read my aliases")),
    h("table.table.alias-table", h("thead", h("tr", [t("Site"), t("Alias"), t("Stands for"), ""].map((label) =>
      h("th", { scope: "col" }, label)))), body),
    h("div.button-row.start", h("button.button", { type: "button",
      onclick: () => { rows.push({ scope: "*", word: "", text: "" }); draw(); body.querySelector("tr:last-child input")?.focus(); } }, // i18n: code
    t("Add an alias"))),
    status,
    h("h4.subsection-title", t("The sites' own")),
    h("label.check", theirs, t(" Read the sites' own aliases")),
    h("p.field-help", t("Every site has these. Its ratings give one alias for each word another site uses for a rating " +
      "(rating_levels in its file says what its ratings mean). Its file can also declare more aliases, or drop " +
      "one, as search_aliases. A site you add is a file in the sites folder (JSON, or a module) and brings its " +
      "own. Your aliases win over a site's.")),
    sitesBox,
    h("div.button-row.start", h("button.button", { type: "button",
      "data-tip": t("The folder of your own site files, read as the app starts."),
      onclick: () => app.api.op("reveal", { folder: "sites" }).catch((err) => app.toast(err.message, "error")) },
    t("Open the sites folder"))));
}

function performanceSection(app) {
  const memory = h("p", t("Measuring…"));
  const measure = () => app.api.op("memory").then((m) => {
    memory.textContent = t("In use now: {size}.", { size: bytes(m.rss) });
  }).catch((err) => { memory.textContent = err.message; });
  measure();
  return h("div.stack", settingsSection(app, "performance"),
    h("h4.subsection-title", t("Memory")), memory,
    h("div.button-row.start", h("button.button", { type: "button",
      "data-tip": t("Let go of what is kept to make repeated searches fast. No file is deleted."),
      onclick: async () => {
        await app.api.op("release_memory");
        app.forget();
        measure();
      } }, t("Release memory"))));
}

function storageSection(app) {
  const cache = h("p.muted", t("Measuring…"));
  const clearCache = h("button.button", { type: "button", disabled: true,
    "data-tip": t("Delete this database's cached thumbnails from the disk. They are fetched again when needed.") },
  t("Clear the thumbnail cache"));
  const db = app.store.get("db");
  const measure = async () => {
    if (!db) { cache.textContent = t("No database is open."); return; }
    try {
      const c = await app.api.op("thumbnail_cache", { db });
      cache.textContent = c.files ? tn("{n} thumbnail, {size}, in {folder}", "{n} thumbnails, {size}, in {folder}", c.files,
        { size: bytes(c.bytes), folder: c.folder })
        : t("No thumbnails are cached: this site's are shown straight from the site.");
      clearCache.disabled = !c.files;
    } catch (err) { cache.textContent = err.message; }
  };
  clearCache.addEventListener("click", async () => {
    clearCache.disabled = true;
    const r = await app.api.op("thumbnail_cache_clear", { db });
    app.toast(tn("Deleted {n} cached thumbnail.", "Deleted {n} cached thumbnails.", r.removed), "ok");
    measure();
  });
  measure();
  const info = app.store.get("info");
  return h("div.stack", h("h4.subsection-title", t("Thumbnails")), cache, h("div.button-row.start", clearCache),
    h("p.field-help", t("Large previews are kept by the browser's own cache.")),
    h("h4.subsection-title", t("Databases")),
    settingField(app, { id: "remove_older_exports", type: "bool", default: false,
      label: t("When a database is updated, delete its older export files"),
      help: t("What an update's window starts with, under More options, where you can choose otherwise for that update. " +
        "The older files are deleted once the new ones are checked.") }),
    h("h4.subsection-title", t("The config folder")),
    h("p", h("code", info.config_dir)),
    h("p.field-help", t("Settings, layouts, post lists, themes, extensions and stored keys live here, outside every database.")),
    h("div.button-row.start", h("button.button", { type: "button",
      onclick: () => app.api.op("reveal", { folder: "config" }).catch((err) => app.toast(err.message, "error")) },
    t("Open the config folder"))));
}

/** What each kind of thing an extension adds is called: the library's registries (as
 * the server names them) and the app's own. */
const KIND_LABELS = {
  filters: N_("filters"), sites: N_("sites"), stages: N_("steps"), "tag ops": N_("tag steps"), // i18n: code (registry kinds)
  attributes: N_("attributes"), parsers: N_("export readers"), groupings: N_("groupings"),
  shapers: N_("shaping steps"), "copy preferences": N_("ways to choose a shared picture's post"), "combine rules": N_("ways to combine several sites' pictures"), metatags: N_("search terms"), "prompt syntaxes": N_("prompt syntaxes"), // i18n: code (registry kinds)
  "profile templates": N_("collection templates"), "template filters": N_("name template filters"), // i18n: code (registry kinds)
  operations: N_("operations"), "agent tools": N_("tools for language models"), // i18n: code (registry kinds)
  "file handlers": N_("file handlers"), "extra tables": N_("extra tables"), // i18n: code (registry kinds)
  "suggestion sources": N_("suggestion sources"), screens: N_("screens"), panels: N_("panels"), // i18n: code (registry kinds)
  actions: N_("actions"), views: N_("views"), widgets: N_("controls"), tooltips: N_("tooltips"),
  settings: N_("settings"), themes: N_("themes"), layouts: N_("layouts"), menus: N_("menus"),
  menuItems: N_("menu items"), contextItems: N_("right-click items"), tileLabels: N_("thumbnail labels"),
  commands: N_("commands"), keybindings: N_("keyboard shortcuts"), suggesters: N_("suggestion sources"),
  points: N_("points for other extensions"), "contribution points": N_("points for other extensions"), // i18n: code (registry kinds)
}; // i18n: code

/** "tag steps: drop_implied" for each kind it adds -- no count, so no plural to get wrong. */
function contributions(record, app) {
  const label = (kind) => (KIND_LABELS[kind] ? t(KIND_LABELS[kind]) : app.points.get(kind)?.label || kind);
  return Object.entries(record || {}).filter(([, names]) => names.length)
    .map(([kind, names]) => t("{kind}: {names}", { kind: label(kind), names: names.join(", ") }));
}

/** What a check found of one extension (the server's `extensions_check`), in words. */
function versionNews(row) {
  const page = row.page || row.repository;
  switch (row.status) {
    case "newer": return [t("{latest} is out.", row), " ",
      h("a", { href: page, target: "_blank", rel: "noopener noreferrer" }, t("What's new"))];
    case "current": return [t("This is the latest.")];
    case "unreleased": return [t("No release of it where it is published.")];
    case "unreadable": return [t("{latest} is the latest, but the version here can't be compared with it.", row)];
    case "no_repository": return [t("It doesn't say where it is published, so it can't be checked.")];
    case "unsupported": return [t("It is published somewhere other than GitHub, so it can't be checked.")];
    case "off": return [t("Switched off, so not checked.")];
    case "not_loaded": return [t("It didn't load, so it can't be checked.")];
    default: return [row.error || ""];
  }
}

/** The check's answer in a line, above the list. Only an extension whose releases were
 * read can be said to have nothing newer out; the rest are named as not checked. */
export function checkSummary(found) {
  const names = (rows) => rows.map((row) => row.name).join(", ");
  const newer = found.filter((row) => row.newer);
  const unknown = found.filter((row) => !["newer", "current", "unreleased"].includes(row.status));
  if (!unknown.length && !newer.length) return t("None has a newer version out.");
  if (unknown.length === found.length) return t("None could be checked: each says why below.");
  return [
    newer.length
      ? t("A newer version is out of: {names}. Install it as you installed the one you have.", { names: names(newer) })
      : t("None of those checked has a newer version out."),
    unknown.length ? t("Not checked: {names}.", { names: names(unknown) }) : null,
  ].filter(Boolean).join(" ");
}

function extensionsSection(app) {
  const news = new Map();
  const said = h("span.muted", { role: "status" });
  const check = h("button.button", { type: "button",
    "data-tip": t("Asks GitHub for each extension's releases, where the extension says it is published. Nothing is downloaded or installed.") },
  t("Check for newer versions"));
  check.addEventListener("click", async () => {
    check.disabled = true;
    fill(said, t("Asking GitHub…"));
    try {
      const found = (await app.api.op("extensions_check", {})).extensions;
      for (const row of found) {
        const line = news.get(row.id);
        if (line) { fill(line, ...versionNews(row)); line.hidden = false; }
      }
      fill(said, checkSummary(found));
    } catch (err) { fill(said); app.toast(err.message, "error"); }
    check.disabled = false;
  });
  const info = app.store.get("info");
  const off = new Set(app.settings.disabled_extensions || []);
  const list = info.extensions;
  const web = new Map(app.extensions.filter((e) => e.id !== "core").map((e) => [e.id, e]));
  return h("div.stack",
    h("p.muted", t("Extensions add filters, sites, steps, panels and more. Each is local code that runs with the " +
      "app's own rights: install only what you trust. Turning one on or off applies when the app starts again.")),
    h("p", t("Put a module or package folder in "), h("code", info.extensions_dir),
      t(", or install a Python package that declares a boorulab extension.")),
    h("div.button-row.start", h("button.button", { type: "button",
      onclick: () => app.api.op("reveal", { folder: "extensions" }).catch((err) => app.toast(err.message, "error")) },
    t("Open the extensions folder")), list.length ? check : null, said),
    list.length ? h("ul.plain.ext-cards", list.map((e) => {
      const line = h("p.field-help", { hidden: true });
      news.set(e.id, line);
      const front = web.get(e.id);
      const error = e.error || front?.error;
      const toggle = h("input", { type: "checkbox", checked: !off.has(e.id), "aria-label": t("Load {name}", { name: e.name }) });
      toggle.addEventListener("change", () => {
        const next = new Set(app.settings.disabled_extensions || []);
        if (toggle.checked) next.delete(e.id); else next.add(e.id);
        app.saveSettings({ disabled_extensions: [...next] });
        app.toast(toggle.checked ? t("{name} loads when the app starts again.", { name: e.name })
        : t("{name} stays off when the app starts again.", { name: e.name }), "info");
      });
      const added = [...contributions(e.contributed, app), ...contributions(front?.contributed, app)];
      return h("li.ext-card",
        h("div.ext-head", h("strong", e.name), e.version ? h("span.muted", ` ${e.version}`) : null,
          h("span.pill", { class: error ? "warn-pill" : undefined },
            error ? t("Did not load") : e.enabled === false ? t("Off") : t("Loaded")),
          h("label.check.ext-toggle", toggle, t("Load at start"))),
        e.description ? h("p", e.description) : null,
        error ? h("p.error", error) : null,
        line,
        added.length ? h("p.field-help", t("Adds {what}.", { what: added.join("; ") })) : null,
        h("p.field-help", t("From {source}.", { source: e.source })));
    })) : h("p.muted", t("None installed.")));
}

export function openSyntaxHelp(app) {
  openDialog({ title: t("Search syntax"), size: "m", body: syntaxGuide(app) });
}

/** Where a problem is reported or a question asked: Help > Report a problem, and About. */
export const ISSUES_URL = "https://github.com/bi-toru-to/boorulab/issues";

export function openAbout(app) {
  const info = app.store.get("info");
  openDialog({ title: t("About BooruLab"), size: "s", body: h("div.stack",
    h("p", h("strong", `BooruLab ${info.version}`)),
    h("p", t("An imageboard's whole catalogue on your disk: query it, filter it, save exactly what you want.")),
    h("p", h("a", { href: ISSUES_URL, target: "_blank", rel: "noopener noreferrer" },
      t("Report a problem or ask a question"))),
    h("p.muted", t("Extension API {api}. Licensed under the Apache License 2.0.", { api: info.api }))) });
}
