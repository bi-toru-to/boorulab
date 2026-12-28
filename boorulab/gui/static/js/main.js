// Boot: load what the server offers, register the core and the extensions, build the
// shell -- a thin menu bar over the screens -- and keep jobs, databases and saved
// searches current. With no database yet, the app opens on Sources; screens that
// search say what is missing until one is added.

import { App } from "./core/app.js";
import { h, clear, fill } from "./core/dom.js";
import { installTooltips } from "./core/tooltip.js";
import { keepDialogSizes } from "./core/dialog.js";
import { setLocale, t, tn } from "./core/i18n.js";
import { menuBar, installShortcuts, installContextMenus, installDropdowns } from "./core/menu.js";
import { watchTheme } from "./core/theme.js";
import { coreExtension } from "./core.js";
import { QueryController } from "./workbench/query.js";
import { countBadge } from "./workbench/funnel.js";
import { loadDatabases, samePath } from "./sources.js";
import { tryFirstSite } from "./workbench/sites.js";
import { registerUserLayouts } from "./layouts.js";
import { setHelpMode } from "./core/tooltip.js";
import { registerEmbedding } from "./embed.js";
import { showKey } from "./core/keymap.js";

const app = new App();

function header() {
  const screens = h("nav.screen-tabs", { "aria-label": t("Screens") });
  const layouts = h("div.segmented.layouts", { role: "radiogroup", "aria-label": t("Layout") });
  const help = h("button.icon-button.help-button", { type: "button", "aria-pressed": "false", dataset: { helpExempt: "" },
    "aria-label": t("Help mode"),
    "data-tip": t("Help mode: click anything to read what it does, instead of doing it ({key}).", { key: showKey("Shift+F1") }),
    onclick: () => setHelpMode(app, !app.helpMode) }, "?");
  app.on("help-mode", (on) => help.setAttribute("aria-pressed", String(on)));
  const jobs = h("button.button.jobs-button", { type: "button", hidden: true,
    "data-tip": t("Saves and runs in progress. Opens the Save layout, which lists them."),
    onclick: () => { app.emit("show-screen", "workbench"); useLayout("save"); } });

  const drawScreens = () => {
    clear(screens);
    for (const s of app.sorted("screens")) {
      screens.append(h("button.tab", { type: "button", dataset: { screen: s.id }, "data-tip": s.help,
        "aria-current": String(app.store.get("screen") === s.id),
        onclick: () => app.emit("show-screen", s.id) }, s.label));
    }
  };
  const drawLayouts = () => {
    clear(layouts);
    layouts.hidden = app.store.get("screen") !== "workbench";
    for (const l of app.sorted("layouts")) {
      layouts.append(h("button.segment", { type: "button", role: "radio",
        "aria-checked": String(app.settings.layout === l.id), "data-tip": l.help,
        "data-tip-kbd": app.keysFor(`layout.${l.id}`)[0], onclick: () => useLayout(l.id) }, l.label));
    }
  };
  app.store.on("screen", () => { drawScreens(); drawLayouts(); });
  // A screen that is loading says so on its tab.
  app.on("screen-busy", ({ id, busy }) =>
    screens.querySelector(`[data-screen="${id}"]`)?.classList.toggle("is-busy", busy)); // i18n: code
  app.store.on("settings", drawLayouts);
  app.on("contribution", ({ kind }) => { if (kind === "screens") drawScreens(); if (kind === "layouts") drawLayouts(); });
  app.store.on("jobs", (state) => {
    const running = (state.jobs || []).filter((j) => j.state === "running" || j.state === "queued").length;
    jobs.hidden = running === 0;
    jobs.textContent = tn("{n} job running", "{n} jobs running", running);
  });
  drawScreens();
  drawLayouts();
  const bar = h("header.menu-bar",
    h("span.brand", h("span.brand-mark", { "aria-hidden": "true" }),
      h("span.brand-name", "BooruLab")),
    menuBar(app), screens, h("div.menu-end", countBadge(app), jobs, layouts, help));
  // Too little room for everything on one line (a narrow window, 200% zoom, a language
  // of long words, more screens): the brand keeps only its icon and the tabs pad less;
  // if that is not enough, the bar takes a second line. Nothing is cut or hidden.
  const wraps = () => {
    const shown = [...bar.children].filter((el) => el.offsetWidth > 0);
    const line = shown[0]?.getBoundingClientRect().bottom ?? 0;
    return shown.some((el) => el.getBoundingClientRect().top >= line);
  };
  const fit = () => {
    bar.classList.remove("is-crowded");
    bar.classList.toggle("is-crowded", wraps());
  };
  const watch = new ResizeObserver(() => setTimeout(fit)); // after the observer's own pass
  for (const el of [bar, ...bar.children]) watch.observe(el);
  return bar;
}

function useLayout(id) {
  if (!app.contrib.layouts.has(id) || app.settings.layout === id) { app.emit("use-layout", id); return; }
  app.emit("use-layout", id);
  app.saveSettings({ layout: id }).catch((err) => app.toast(err.message, "error"));
}

async function switchDb(name) {
  app.forget();
  app.store.set({ db: name, catalog: await app.api.op("catalog", { db: name }) });
  loadSavedSearches();
  app.qc.reread();
}

/** After a database was added, forgotten, built or topped up. */
async function databasesChanged(detail = {}) {
  const before = app.store.get("db");
  const { databases } = await loadDatabases(app);
  const ready = databases.filter((d) => d.built && !d.busy);
  // The first database to arrive, or the open one gone: the screens that search are
  // built for one database, so the page starts again around another.
  if (!before) { if (ready.length) location.reload(); return; }
  if (!databases.some((d) => d.name === before)) {
    if (ready.length) await switchDb(ready[0].name);
    else location.reload();
    return;
  }
  if (detail.rebuilt === before && ready.some((d) => d.name === before)) await switchDb(before);
}

/** What a screen that searches shows while there is no database to search. */
function needsDatabase(el) {
  const first = tryFirstSite(app);
  fill(el, h("div.empty.center", h("p", t("No database yet.")), first,
    h("p.muted", t("Build a database in Sources: from a site's exports, or from a search through a site's API.")),
    h("div.button-row.center", h(first ? "button.button" : "button.button.primary", { type: "button",
      onclick: () => app.emit("show-screen", "sources") }, t("Go to Sources")))));
  return {};
}

function mountScreens(host) {
  const mounted = new Map();
  const show = (id) => {
    const spec = app.contrib.screens.get(id) || app.sorted("screens")[0];
    for (const [key, m] of mounted) m.el.hidden = key !== spec.id;
    if (!mounted.has(spec.id)) {
      const el = h("div.screen", { dataset: { screen: spec.id } });
      host.append(el);
      const waiting = Boolean(spec.needsDb && !app.store.get("db"));
      const render = waiting ? () => needsDatabase(el) : () => spec.render(el, app);
      mounted.set(spec.id, { el, waiting, instance: app.guard(el, spec.label, render) });
    }
    mounted.get(spec.id).instance.show?.();
    app.store.set({ screen: spec.id });
  };
  app.on("show-screen", show);
  // A database chosen at last -- the first site searched live, say: the screens that
  // were showing "No database yet" are mounted again, for real.
  app.store.on("db", () => {
    if (!app.store.get("db")) return;
    const shown = app.store.get("screen");
    for (const [key, m] of mounted) if (m.waiting) { m.el.remove(); mounted.delete(key); }
    if (shown && !mounted.has(shown)) show(shown);
  });
  show(app.store.get("db") ? "workbench" : "sources");
}

function trackJobs() {
  const byId = new Map();
  const publish = () => app.store.set({ jobs: [...byId.values()].sort((a, b) => b.id - a.id) });
  app.api.op("jobs").then((jobs) => { jobs.forEach((j) => byId.set(j.id, j)); publish(); }).catch(() => {});
  // "Remove from the list" forgets every run of that job.
  app.on("job-forget", (id) => {
    const key = byId.get(id)?.key;
    for (const [jid, job] of byId) if (jid === id || (key && job.key === key)) byId.delete(jid);
    publish();
  });
  app.api.events((message) => {
    if (message.type === "job") {
      const was = byId.get(message.job.id)?.state;
      byId.set(message.job.id, { ...byId.get(message.job.id), ...message.job });
      // A build, fetch or top-up changes what a database holds -- and closes it meanwhile.
      if (message.job.operation.startsWith("database_") && was !== message.job.state) {
        const root = message.job.folder;
        const db = (app.store.get("databases") || []).find((d) => root && samePath(d.root, root));
        databasesChanged({ rebuilt: message.job.state === "done" ? db?.name : null }).catch(() => {});
      }
      if (message.job.state === "done" && message.job.result?.posts_error) {
        // The database is built and whole; only the posts newer than the exports are missing.
        app.toast(t("{job}: finished, but the tags and details of posts newer than the exports were not added: {why}. " +
          "“Update…” on the database's card adds them.", { job: message.job.title, why: message.job.result.posts_error }), "error");
      } else if (message.job.state === "done" && message.job.result?.passed_over) {
        // A site that can't list its posts oldest first: a stop leaves a gap.
        app.toast(t("{job}: finished, but it stopped at BooruLab's limit on pages of posts per run, before it had read every newer post. " +
          "BooruLab can't list this site's posts oldest first, so some newer posts may have been missed, and later updates do not go back for them.",
        { job: message.job.title }), "info");
      } else if (message.job.state === "done" && message.job.result?.more) {
        // The API was asked as often as one update may ask it; what was added has no gap.
        app.toast(t("{job}: finished, but the site may still have newer posts: it stopped at BooruLab's limit on pages of posts per run. " +
          "“Update…” on the database's card carries on from there.", { job: message.job.title }), "info");
      } else if (message.job.state === "done") {
        app.toast(t("{job}: finished.", { job: message.job.title }), "ok", message.job.folder
          ? { label: t("Open the folder"), run: () => app.api.op("reveal", { job: message.job.id }) } : null);
      }
      const left = message.job.state === "done" && message.job.result?.download?.left;
      if (left?.length) {
        app.toast(tn("{n} older export file could not be deleted. A program may have it open, or it may be read-only: {files}",
          "{n} older export files could not be deleted. A program may have them open, or they may be read-only: {files}",
          left.length, { files: left.map((path) => path.split(/[\\/]/).pop()).join(", ") }), "info");
      }
      if (message.job.state === "failed") app.toast(t("{job}: {error}", { job: message.job.title, error: message.job.error?.message }), "error");
      if (message.job.state === "cancelled" && message.job.can_rerun) {
        app.toast(t("{job}: stopped.", { job: message.job.title }), "info",
          { label: t("Resume"), run: () => app.api.op("job_resume", { id: message.job.id }) });
      }
    } else if (message.type === "event") {
      const job = byId.get(message.job);
      if (!job) return;
      // The server's account: the step at hand, and for a run the share of the whole.
      if (message.progress) job.progress = message.progress;
    }
    publish();
  }, (connected) => {
    // Said in words, not only by the menu bar's colour: a reader may not see the colour.
    document.body.classList.toggle("is-offline", !connected);
    offlineNote().hidden = connected;
  });
}

let offlineBox = null;
/** The note shown while the page has lost its connection to the server. */
function offlineNote() {
  if (!offlineBox) {
    offlineBox = h("div.offline-note", { role: "status", hidden: true },
      t("Not connected to BooruLab. Trying again. If it has stopped, start it again (boorulab app) and reload this page."));
    document.body.append(offlineBox);
  }
  return offlineBox;
}

async function loadLists() {
  try { app.store.set({ lists: await app.api.op("lists") }); } catch { app.store.set({ lists: [] }); }
}

async function loadSavedSearches() {
  try {
    app.store.set({ savedSearches: await app.api.op("searches", { db: app.store.get("db") }) });
  } catch { app.store.set({ savedSearches: [] }); }
}

/** What the Workbench opens with: a search in the address first, then the setting. */
async function openingSearch() {
  const fromAddress = new URLSearchParams(location.hash.slice(1)).get("q");
  if (fromAddress !== null) return { text: fromAddress };
  const how = app.settings.open_with || "none";
  if (how === "last" && app.settings.last_search) return { text: app.settings.last_search };
  if (how.startsWith("saved:")) {
    const saved = (app.store.get("savedSearches") || []).find((s) => s.name === how.slice(6));
    if (saved) return saved;
  }
  return null;
}

// The search lives in the address (#q=...), so a reload, a bookmark or a link opens
// the same search.
function keepSearchInAddress() {
  app.store.on("revision", () => {
    const text = app.store.get("text");
    // The page's own ?lang= stays.
    history.replaceState(null, "", `${location.pathname}${location.search}${text ? `#${new URLSearchParams({ q: text })}` : ""}`);
  });
  window.addEventListener("hashchange", () => {
    const q = new URLSearchParams(location.hash.slice(1)).get("q");
    if (q !== null && q !== app.store.get("text")) app.qc.setText(q, { now: true });
  });
}

/** Speak the language the server resolved: its texts here, its code on the page and on
 * every request, so the server's own words come back in it too. */
function useLocale(locale) {
  setLocale(locale);
  app.api.setLanguage(locale.lang);
  document.documentElement.lang = locale.lang === "qps" ? "en" : locale.lang;
  document.documentElement.dir = locale.dir === "rtl" ? "rtl" : "ltr";
}

async function boot() {
  const root = document.getElementById("app");
  installDropdowns();
  installTooltips(app);
  try {
    // The language first: the answers after it come in it.
    const want = new URLSearchParams(location.search).get("lang");
    useLocale(await app.api.op("locale", { accept: [...(navigator.languages || [])], want })
      .catch(() => ({ lang: "en", strings: {} })));
    const [info, { settings, problem }, themes] = await Promise.all([
      app.api.op("info"), app.api.op("settings"), app.api.op("themes")]);
    // The first database that can be searched; none, and the app opens on Sources.
    const first = info.databases.find((d) => d.name === info.default_db && d.built)
      || info.databases.find((d) => d.built);
    app.store.set({ info, settings, db: first?.name ?? null, databases: info.databases });
    app.use(coreExtension, { id: "core", source: "built-in" });
    // Settings extensions declared in Python, as theirs: after the app's own, before any
    // web part, so neither can take one over.
    app.registerServerSettings(info.settings);
    registerUserLayouts(app);
    app.store.on("settings", () => registerUserLayouts(app));
    for (const theme of themes.filter((theme) => theme.href)) app.registerTheme({ id: theme.name, label: theme.label, href: theme.href, order: theme.order });
    await app.loadExtensions(info.extensions);
    watchTheme(app);
    if (first) {
      const [catalog] = await Promise.all([app.api.op("catalog", { db: first.name }), loadSavedSearches()]);
      app.store.set({ catalog });
    }
    app.qc = new QueryController(app);
    registerEmbedding(app);
    app.on("searches-changed", loadSavedSearches);
    app.on("lists-changed", loadLists);
    app.on("databases-changed", (detail) => databasesChanged(detail).catch((err) => app.toast(err.message, "error")));
    app.on("switch-db", (name) => switchDb(name).catch((err) => app.toast(err.message, "error")));
    app.on("use-db", async (name) => {
      if (name !== app.store.get("db")) await switchDb(name);
      app.emit("show-screen", "workbench");
    });
    loadLists();
    app.on("set-layout", useLayout);
    app.on("focus-search", () => {
      if (app.settings.search_bar === false) app.saveSettings({ search_bar: true });
      requestAnimationFrame(() => document.querySelector(".toolbar .search-input")?.focus()); // i18n: code
    });
    fill(root, header(), h("div.screens"));
    root.removeAttribute("aria-busy");
    mountScreens(root.querySelector(".screens"));
    keepDialogSizes({
      get: (key) => app.settings.dialog_sizes?.[key] || null,
      set: (key, size) => {
        const all = { ...(app.settings.dialog_sizes || {}) };
        delete all[key];
        if (size) all[key] = size;
        // The most recent few dozen: a dialog whose title names a post or a search
        // would otherwise add one each time.
        const keys = Object.keys(all);
        for (const old of keys.slice(0, Math.max(0, keys.length - 40))) delete all[old];
        app.saveSettings({ dialog_sizes: all }).catch(() => {});
      },
    });
    installShortcuts(app);
    installContextMenus(app);
    trackJobs();
    keepSearchInAddress();
    const opening = first ? await openingSearch() : null;
    if (opening) {
      if (opening.text || !opening.query) app.qc.setText(opening.text || "", { now: true });
      else app.qc.setQuery(opening.query);
    }
    if (problem) app.toast(problem, "error");
    for (const e of app.extensions.filter((x) => x.error)) app.toast(t("Extension {name}: {error}", { name: e.name, error: e.error }), "error");
  } catch (err) {
    console.error(err);
    fill(root, h("div.boot.error", { role: "alert" },
      h("p", t("BooruLab could not open the catalogue.")), h("p", err.message)));
  }
}

boot();
