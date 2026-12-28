// The core's own contributions, registered through the same API an extension uses:
// screens, panels, views, widgets, actions, layouts, menus, right-click entries,
// settings, and the tooltip provider that turns the registries' help into every
// control's tooltip.

import { asKey, idsOf, keyOf, rowOf } from "./workbench/rows.js";
import { bytes, copyText } from "./core/dom.js";
import { onMac } from "./core/keymap.js";
import { CORE_WIDGETS, groupsNote } from "./core/widgets.js";
import { canRedo, canUndo, undo, undoOverDialog } from "./core/undo.js";
import { NARROW, workbenchScreen } from "./workbench/workbench.js";
import { collectionsScreen, whyNotRenamed } from "./collections.js";
import { sourcesScreen, addDatabase, fetchDatabase, downloadDatabase } from "./sources.js";
import { tagsScreen } from "./tags.js";
import { historyScreen } from "./history.js";
import { filtersPanel, inspectorPanel, savedPanel, jobsPanel, listsPanel, openSaved, deleteSaved, openJobFolder, resumeJob } from "./workbench/panels.js";
import { funnelPanel } from "./workbench/funnel.js";
import { queryPanel, openSearchEditor, openFilterMenu, openChipEditor, saveSearchPrompt, sortLabel,
  tagModes, UNSORTED } from "./workbench/search.js";
import { gridView, tableView, statsView } from "./workbench/views.js";
import { TILE_LABELS, tileLabelMenu } from "./workbench/tile_labels.js";
import { registerCoreActions, openCollectDialog, copyQueryAs } from "./workbench/actions.js";
import { saveForm, openSaveDialog } from "./workbench/save.js";
import { addToList, moveIntoList, linkFile, listFromFiles, listTerm } from "./workbench/lists.js";
import { confirmDialog } from "./core/dialog.js";
import { openSettings, openSyntaxHelp, openAbout, ISSUES_URL } from "./dialogs.js";
import { openShortcuts, keyboardSection } from "./keyboard.js";
import { t, tn } from "./core/i18n.js";
import { saveLayoutAs, renameLayout, deleteLayout, resetLayout, effectiveLayout } from "./layouts.js";
import { setHelpMode } from "./core/tooltip.js";
import { folderField, schemaForm } from "./core/form.js";
import { tagSection } from "./workbench/save_tags.js";

function filterTip(app, name) {
  const field = app.catalog?.filters.find((f) => f.name === name);
  if (!field) return null;
  const parts = [`${field.label}${field.unit ? ` (${field.unit})` : ""}: ${field.help || t("No description.")}`];
  if (field.media?.length) parts.push(t("Applies to {media} posts only.", { media: field.media.join(", ") }));
  const meta = app.catalog.metatags.find((m) => m.fields.includes(name));
  parts.push(t("In the search: {term}", { term: `${meta ? meta.name : name}:…` }));
  return parts.join(" ");
}

/** Redo has two usual keys; menus show the first, the one this computer's own apps use. */
const redoKeys = () => (onMac() ? ["Ctrl+Shift+Z", "Ctrl+Y"] : ["Ctrl+Y", "Ctrl+Shift+Z"]);
const toggle = (key) => (app) => app.saveSettings({ [key]: app.settings[key] === false });
/** A side's panels: shown or hidden beside the results, or, in a narrow window where
 * they are drawers over the results, opened or closed. */
const togglePanels = (side) => (app) => (window.matchMedia(NARROW).matches
  ? app.emit("drawer", side) : toggle(`${side}_panels`)(app));
const shown = (key) => (app) => app.settings[key] !== false;
const hasResults = (app) => !app.store.get("idle") && !!app.store.get("count");
/** Why a live search's posts can't be saved or collected as they are, and the way there. */
const keepLiveFirst = () => t("A live search is saved by keeping it first: “Keep these…” fetches its posts' tags and details into a database.");
// A post is named by its key (workbench/rows.js): its id, or site and id together in a
// search over several sites, where two posts can share an id.
// A right-clicked post says both: `id`, its own, and `key`.
const keyIn = (ctx) => asKey(ctx.key ?? ctx.id);
const post = (app, ctx) => rowOf(app.store.get("posts"), keyIn(ctx));
/** The posts a right-click acts on, by key: every picked one, if the clicked post is picked. */
const group = (app, ctx) => {
  const picked = app.store.get("picked") || new Set();
  return picked.has(keyIn(ctx)) && picked.size > 1 ? [...picked] : [keyIn(ctx)];
};
const md5s = (app, keys) => keys.map((key) => rowOf(app.store.get("posts"), key)?.md5).filter(Boolean);
/** Their post ids, as each site numbers them. */
const ids = (app, keys) => idsOf(app.store.get("posts"), keys);

/** "Rebuild everything": every table built again from the exports, asked first -- it
 * takes minutes on a large site and the database can't be searched meanwhile. */
export async function rebuildEverything(app, name, confirm = confirmDialog) {
  const ok = await confirm({ title: t("Rebuild all of {name}?", { name }), confirm: t("Rebuild everything"),
    body: t("Every table is built again from the exports, the ones that are up to date too. " +
      "That reads the whole export: minutes for a large site, and the database is closed meanwhile. " +
      "If it stops or fails, the tables you have now are put back. Your exports, saved files and " +
      "collections are not touched.") });
  if (!ok) return false;
  try {
    await app.api.op("database_build", { db: name, force: true });
    app.toast(t("Rebuilding. Progress shows in Sources and Jobs."), "ok");
  } catch (err) {
    app.toast(err.message, "error");
  }
  return true;
}

export const coreExtension = {
  name: "core",
  api: 1,
  setup(app) {
    // -- screens and panels --------------------------------------------------------
    app.registerScreen({ id: "workbench", label: t("Workbench"), order: 10,
      help: t("Search, filter and look through the catalogue, then save what you selected."),
      needsDb: true, render: workbenchScreen });
    app.registerScreen({ id: "collections", label: t("Collections"), order: 20,
      help: t("Sets of saved searches, each with its folder: plan them, run them, keep them up to date."),
      needsDb: true, render: collectionsScreen });
    app.registerScreen({ id: "tags", label: t("Tags"), order: 30,
      help: t("Look a tag up: its category, count, old names and the tags that go with it. You can also check a prompt or export tag lists."),
      needsDb: true, render: tagsScreen });
    app.registerScreen({ id: "history", label: t("History"), order: 40,
      help: t("What each save wanted and what landed, folder by folder. You can make a post list of any of it."),
      needsDb: true, render: historyScreen });
    app.registerScreen({ id: "sources", label: t("Sources"), order: 80,
      help: t("The databases the app opens, building them from a site's exports, keeping them current, and API keys."),
      render: sourcesScreen });

    app.registerPanel({ id: "query", title: t("Query"),
      help: t("Quick filters, and the terms of the search as chips: click one to change it."),
      render: queryPanel });
    app.registerPanel({ id: "filters", title: t("Filters"),
      help: t("Every filter, by group. The search text and these controls edit the same query."),
      render: filtersPanel });
    app.registerPanel({ id: "funnel", title: t("Funnel"),
      help: t("How many posts the search selects, and what each filter step removed."),
      render: funnelPanel });
    app.registerPanel({ id: "inspector", title: t("Inspector"),
      help: t("The selection's common and characteristic tags, or one post in full when you pick it."),
      render: inspectorPanel });
    app.registerPanel({ id: "saved", title: t("Saved searches"),
      help: t("Searches kept under a name, beside this database."), render: savedPanel });
    app.registerPanel({ id: "lists", title: t("Post lists"),
      help: t("Files of post ids or md5s that a search names, e.g. list:name or -list:name. Click one to search it."),
      render: listsPanel });
    app.registerPanel({ id: "jobs", title: t("Jobs"),
      help: t("Saves and runs in progress and finished, with a way to stop them."), render: jobsPanel });
    app.registerPanel({ id: "save", title: t("Save"),
      help: t("Where and how these posts would be saved, with the plan before anything is fetched."),
      render: (container) => {
        const form = saveForm(app, { compact: true });
        container.append(form);
        return { destroy: form.destroy };
      } });

    // The app's forms, for extensions' web parts as for its own dialogs (see app.ui).
    Object.assign(app.ui, {
      schemaForm,
      /** The Save dialog's tag-file options, editing `options` in place. */
      tagFiles: (options, onChange) => tagSection(app, { tag_files: true, tag_options: options },
        () => onChange?.(options), { toggle: false }),
      /** A folder's path, typed or chosen in the system's dialog: {input, element}. */
      folderField: (options) => folderField(app, options),
    });
    app.registerView({ id: "grid", label: t("Grid"), order: 10, help: t("Thumbnails, in the search's order."), render: gridView });
    app.registerView({ id: "table", label: t("Table"), order: 20, help: t("One row per post: score, size, date."), render: tableView });
    app.registerView({ id: "stats", label: t("Stats"), order: 30,
      help: t("What the selection is made of: ratings, media, file types, scores and years."), render: statsView });

    for (const [type, create] of Object.entries(CORE_WIDGETS)) app.registerWidget(type, create);
    registerCoreActions(app);

    app.registerLayout({ id: "browse", label: t("Browse"), order: 10, shortcut: "Alt+1",
      help: t("The results alone, as large as they can be."), docks: { left: [], right: [], bottom: [] } });
    app.registerLayout({ id: "curate", label: t("Curate"), order: 20, shortcut: "Alt+2",
      help: t("The query and filters on the left; the funnel and the inspector on the right."),
      docks: { left: ["query", "filters", "saved", "lists"], right: ["funnel", "inspector"], bottom: [] } });
    app.registerLayout({ id: "save", label: t("Save"), order: 30, shortcut: "Alt+3",
      help: t("The query and saved searches on the left; the save form and jobs on the right."),
      docks: { left: ["query", "saved", "lists"], right: ["save", "jobs"], bottom: [] } });

    // -- menus ------------------------------------------------------------------------
    const menu = (id, label, order) => app.registerMenu({ id, label, order });
    menu("file", t("File"), 10);
    menu("edit", t("Edit"), 20);
    menu("view", t("View"), 30);
    menu("search", t("Search"), 40);
    menu("help", t("Help"), 90);
    let n = 0;
    const item = (menuId, spec) => app.registerMenuItem({ menu: menuId, id: `${menuId}-${++n}`, order: n, ...spec });
    const sep = (menuId) => item(menuId, { separator: true });
    // An entry that is a command: an id that stays put ("edit.undo"), which keys are
    // bound to -- in Settings > Keyboard, or by an extension. `title` names the command
    // where the menu's words alone would not ("Search bar").
    const cmd = (menuId, id, { checked, title, ...spec }) => {
      app.registerCommand({ id, ...spec, label: title || spec.label });
      item(menuId, { id, command: id, label: spec.label, checked });
    };

    cmd("file", "file.save", { label: t("Save posts…"), shortcut: "Ctrl+S", enabled: hasResults, run: openSaveDialog,
      why: (a) => (a.qc?.live ? keepLiveFirst() : t("Nothing to save yet: this search hasn't found any posts.")),
      help: t("Save what the search selects, with the plan first.") });
    cmd("file", "file.collect", { label: t("Add to collection…"), enabled: hasResults, run: openCollectDialog,
      why: (a) => (a.qc?.live ? keepLiveFirst() : t("Nothing to add yet: this search hasn't found any posts.")) });
    sep("file");
    // The three ways to a database, as Sources lists them. None downloads an image or a video.
    cmd("file", "file.build-database", { label: t("Build from a site's exports…"), run: (a) => downloadDatabase(a),
      help: t("Download the export files a site lists and build a database from them: every post's tags " +
        "and details. No images or videos are downloaded.") });
    cmd("file", "file.add-database", { label: t("Add a folder…"), run: addDatabase,
      help: t("A folder holding export files you downloaded yourself (posts, tags…) or a database built before. " +
        "Nothing is downloaded.") });
    cmd("file", "file.fetch", { label: t("Fetch from a site…"), run: fetchDatabase,
      help: t("Make a new database by running a search through a site's API: the tags and details of the " +
        "posts it finds. No images or videos are downloaded.") });
    sep("file");
    const COPY_AS = [["text", t("search text"), "edit.copy-search"], ["python", "Python", "edit.copy-search-python"], // i18n: code
      ["json", "JSON", "edit.copy-search-json"]];
    item("file", { label: t("Copy search as"), items: (a) => COPY_AS.map(([form, label, id]) => ({
      label, shortcut: a.keysFor(id)[0], run: () => copyQueryAs(a, form) })) });
    sep("file");
    cmd("file", "app.settings", { label: t("Settings…"), shortcut: "Ctrl+,", run: (a) => openSettings(a) });
    cmd("file", "app.extensions", { label: t("Extensions…"), run: (a) => openSettings(a, "extensions"),
      help: t("What each extension adds, where it came from, and whether it loads.") });
    cmd("file", "app.release-memory", { label: t("Release memory"), help: t("Let go of what is kept to make repeated searches fast."),
      run: async (a) => {
        const r = await a.api.op("release_memory");
        a.forget();
        a.toast(t("Memory in use: {before}, now {after}.", { before: bytes(r.before), after: bytes(r.after) }), "ok");
      } });

    cmd("edit", "edit.undo", { label: t("Undo"), shortcut: "Ctrl+Z", enabled: canUndo, run: undo, overDialog: undoOverDialog,
      why: () => t("There is nothing to undo here."),
      help: t("Undo what the newest notice offers to undo, or the last change to the search.") });
    cmd("edit", "edit.redo", { label: t("Redo search change"), shortcut: redoKeys(), enabled: canRedo, run: (a) => a.qc.redo() });
    sep("edit");
    cmd("edit", "edit.clear-search", { label: t("Clear the search"), run: (a) => a.qc.setText("", { now: true }) });
    cmd("edit", "edit.copy-search", { label: t("Copy the search text"), run: (a) => copyQueryAs(a, "text") });
    app.registerCommand({ id: "edit.copy-search-python", label: t("Copy the search as Python"),
      run: (a) => copyQueryAs(a, "python") });
    app.registerCommand({ id: "edit.copy-search-json", label: t("Copy the search as JSON"),
      run: (a) => copyQueryAs(a, "json") });
    cmd("edit", "edit.pick-all", { label: t("Pick every post shown"), shortcut: "Ctrl+A",
      enabled: (a) => (a.store.get("posts") || []).length > 0,
      run: (a) => a.store.set({ picked: new Set(a.store.get("posts").map(keyOf)) }) });
    cmd("edit", "edit.pick-none", { label: t("Pick none"), shortcut: "Escape",
      enabled: (a) => a.store.get("selected") != null || (a.store.get("picked")?.size ?? 0) > 0,
      run: (a) => a.store.set({ selected: null, picked: new Set(), pickAnchor: null }) });

    cmd("view", "view.search-bar", { label: t("Search bar"), title: t("Show or hide the search bar"), shortcut: "Ctrl+Shift+F", checked: shown("search_bar"), run: toggle("search_bar") });
    cmd("view", "view.left-panels", { label: t("Left panels"), title: t("Show or hide the left panels"), shortcut: "Ctrl+B", checked: shown("left_panels"), run: togglePanels("left") });
    cmd("view", "view.right-panels", { label: t("Right panels"), title: t("Show or hide the right panels"), shortcut: "Ctrl+Alt+B", checked: shown("right_panels"), run: togglePanels("right") });
    sep("view");
    const userLayout = (a) => !!(a.settings.layouts || {})[a.settings.layout]?.user;
    app.registerCommand({ id: "layout.save-as", label: t("Save as a new layout…"), run: (a) => saveLayoutAs(a),
      help: t("Keep the panels as they are now, and the docks' sizes, under a name.") });
    app.registerCommand({ id: "layout.reset", label: t("Reset this layout"),
      enabled: (a) => effectiveLayout(a, a.settings.layout).modified,
      help: t("Put a built-in layout's panels and sizes back as they came."), run: (a) => resetLayout(a, a.settings.layout) });
    item("view", { label: t("Layout"), items: (a) => [
      ...a.sorted("layouts").map((l) => ({ label: l.label, shortcut: a.keysFor(`layout.${l.id}`)[0],
        checked: a.settings.layout === l.id, run: () => a.emit("set-layout", l.id) })),
      { separator: true },
      { label: t("Save as a new layout…"), run: () => saveLayoutAs(a), shortcut: a.keysFor("layout.save-as")[0],
        help: t("Keep the panels as they are now, and the docks' sizes, under a name.") },
      { label: t("Rename this layout…"), enabled: userLayout(a), run: () => renameLayout(a, a.settings.layout) },
      { label: t("Delete this layout…"), enabled: userLayout(a), run: () => deleteLayout(a, a.settings.layout) },
      { label: t("Reset this layout"), enabled: effectiveLayout(a, a.settings.layout).modified,
        shortcut: a.keysFor("layout.reset")[0],
        help: t("Put a built-in layout's panels and sizes back as they came."), run: () => resetLayout(a, a.settings.layout) },
    ] });
    const placed = (a, id) => Object.values(a.store.get("arrangement") || {}).some((ids) => ids.includes(id));
    item("view", { label: t("Panels"), items: (a) => a.sorted("panels").map((p) => ({ label: p.title, checked: placed(a, p.id),
      shortcut: a.keysFor(`panel.${p.id}`)[0],
      help: p.help, run: () => a.emit("panel-toggle", p.id) })) });
    item("view", { label: t("Results as"), items: (a) => a.sorted("views").map((v) => ({ label: v.label,
      shortcut: a.keysFor(`results.${v.id}`)[0],
      checked: a.store.get("view") === v.id, run: () => a.emit("use-view", v.id) })) });
    item("view", { label: t("Thumbnail labels"), items: tileLabelMenu,
      help: t("What each thumbnail shows of its post: id, score, favourites, rating and more.") });
    cmd("view", "view.larger-thumbnails", { label: t("Larger thumbnails"), run: (a) => a.saveSettings({ tile_size: Math.min(400, (a.settings.tile_size || 180) + 30) }) });
    cmd("view", "view.smaller-thumbnails", { label: t("Smaller thumbnails"), run: (a) => a.saveSettings({ tile_size: Math.max(90, (a.settings.tile_size || 180) - 30) }) });
    item("view", { label: t("Theme"), items: (a) => [{ label: t("Follow the system"), checked: a.settings.theme === "system",
      run: () => a.saveSettings({ theme: "system" }) }, ...a.themeList().map((theme) => ({ label: theme.label,
      checked: a.settings.theme === theme.id, run: () => a.saveSettings({ theme: theme.id }) }))] });

    cmd("search", "search.add-filter", { label: t("Add a filter…"), shortcut: "F", run: (a) => {
      const anchor = document.querySelector(".add-filter") || document.querySelector(".menu-title");
      openFilterMenu(a, anchor);
    } });
    cmd("search", "search.expand", { label: t("Expand the search…"), shortcut: "F2", run: openSearchEditor });
    cmd("search", "search.focus", { label: t("Focus the search"), shortcut: "/", run: (a) => a.emit("focus-search") });
    sep("search");
    cmd("search", "search.save", { label: t("Save this search…"), run: (a) => saveSearchPrompt(a, document.querySelector(".search-box") || document.body) });
    item("search", { label: t("Saved searches"), items: () => (app.store.get("savedSearches") || []).map((s) => ({
      label: s.name, run: () => openSaved(app, s) })) });
    item("search", { label: t("Sort"), items: (a) => !a.catalog ? [] : [{ label: t(UNSORTED), checked: !a.store.get("query").sort_by,
      run: () => a.qc.update({ sort_by: null }) }, ...a.catalog.sorts.map((s) => ({ label: sortLabel(s.value),
      checked: a.store.get("query").sort_by === s.value, run: () => a.qc.update({ sort_by: s.value }) }))] });
    sep("search");
    cmd("search", "search.show-everything", { label: t("Show everything"), help: t("Run an empty search: every post."),
      run: (a) => a.qc.setText("", { now: true }) });

    cmd("help", "help.mode", { label: t("Help mode"), shortcut: "Shift+F1", checked: (a) => !!a.helpMode,
      help: t("Click anything to read what it does, instead of doing it. Escape leaves."),
      run: (a) => setHelpMode(a, !a.helpMode) });
    cmd("help", "help.syntax", { label: t("Search syntax"), shortcut: "F1", run: openSyntaxHelp });
    cmd("help", "help.shortcuts", { label: t("Keyboard shortcuts"), run: openShortcuts });
    cmd("help", "help.report", { label: t("Report a problem"),
      help: t("Opens BooruLab's issue tracker in your browser, to report a problem or ask a question."),
      run: () => window.open(ISSUES_URL, "_blank", "noopener,noreferrer") });
    sep("help");
    cmd("help", "help.update", { label: t("Update BooruLab…"),
      help: t("See whether a newer BooruLab is out. The portable zip updates itself; any other install is told how."),
      run: (a) => import("./update.js").then((m) => m.openUpdate(a)) });
    cmd("help", "help.about", { label: t("About BooruLab"), run: openAbout });

    // -- right-click ------------------------------------------------------------------
    let c = 0;
    const ctxItem = (target, spec) => app.registerContextItem({ target, id: `${target}-${++c}`, order: c, ...spec });
    ctxItem("post", { label: t("Enlarge"), run: (ctx, a) => a.emit("enlarge", keyIn(ctx)) });
    ctxItem("post", { label: t("Show in the inspector"), run: (ctx, a) => a.store.set({ selected: keyIn(ctx) }) });
    ctxItem("post", { label: t("Open on the site"), when: (ctx, a) => !!post(a, ctx)?.page,
      run: (ctx, a) => window.open(post(a, ctx).page, "_blank", "noopener,noreferrer") });
    ctxItem("post", { separator: true });
    ctxItem("post", { label: (ctx, a) => tn("Leave this post out", "Leave these {n} posts out", group(a, ctx).length),
      run: (ctx, a) => a.qc.leaveOut(group(a, ctx)) });
    ctxItem("post", { label: (ctx, a) => tn("Only this post", "Only these {n} posts", group(a, ctx).length),
      run: (ctx, a) => a.qc.onlyThese(group(a, ctx)) });
    ctxItem("post", { label: (ctx, a) => tn("Add to a list…", "Add these {n} to a list…", group(a, ctx).length),
      run: (ctx, a) => addToList(a, a.qc.portable(group(a, ctx))) });
    ctxItem("post", { label: (ctx, a) => tn("Copy the post id", "Copy {n} post ids", group(a, ctx).length),
      run: (ctx, a) => copyText(ids(a, group(a, ctx)).join("\n")).then(() => a.toast(t("Copied."), "ok")) });
    ctxItem("post", { label: (ctx, a) => tn("Copy the md5", "Copy {n} md5s", group(a, ctx).length),
      when: (ctx, a) => md5s(a, group(a, ctx)).length > 0,
      run: (ctx, a) => copyText(md5s(a, group(a, ctx)).join("\n")).then(() => a.toast(t("Copied."), "ok")) });

    // The same for the post selected (or those picked with it), from the keyboard: no
    // keys of their own, for you to give them in Settings > Keyboard.
    const chosen = (a) => {
      const id = a.store.get("selected") ?? [...(a.store.get("picked") || [])][0];
      return id == null ? null : { key: String(id), id: String(rowOf(a.store.get("posts"), id)?.id ?? id) };
    };
    const postCmd = (id, label, run, when) => app.registerCommand({ id: `post.${id}`, label,
      enabled: (a) => !!chosen(a) && (!when || when(chosen(a), a)), run: (a) => run(chosen(a), a) });
    postCmd("enlarge", t("Enlarge the selected post"), (ctx, a) => a.emit("enlarge", keyIn(ctx)));
    postCmd("open-site", t("Open the selected post on the site"),
      (ctx, a) => window.open(post(a, ctx).page, "_blank", "noopener,noreferrer"), (ctx, a) => !!post(a, ctx)?.page);
    postCmd("leave-out", t("Leave the selected posts out"), (ctx, a) => a.qc.leaveOut(group(a, ctx)));
    postCmd("only", t("Only the selected posts"), (ctx, a) => a.qc.onlyThese(group(a, ctx)));
    postCmd("add-to-list", t("Add the selected posts to a list…"), (ctx, a) => addToList(a, a.qc.portable(group(a, ctx))));
    postCmd("copy-id", t("Copy the selected posts' ids"),
      (ctx, a) => copyText(ids(a, group(a, ctx)).join("\n")).then(() => a.toast(t("Copied."), "ok")));
    // An enlarged post's keys: read only there (lightbox.js), so they meet no others.
    const postKey = (id, label, shortcut) => app.registerCommand({ id: `lightbox.${id}`, scope: "lightbox",
      label, shortcut, run: (a) => a.emit("lightbox", id) });
    postKey("previous", t("Previous post"), "ArrowLeft");
    postKey("next", t("Next post"), "ArrowRight");
    postKey("zoom-in", t("Zoom in"), ["+", "="]);
    postKey("zoom-out", t("Zoom out"), "-");
    postKey("fit", t("Fit the post to the window"), "0");
    postKey("original", t("Show the post at its own size"), "1");

    ctxItem("tag", { label: t("Require"), run: (ctx, a) => a.qc.addTerm(ctx.tag) });
    ctxItem("tag", { label: t("Exclude"), run: (ctx, a) => a.qc.addTerm(`-${ctx.tag}`) });
    ctxItem("tag", { label: t("Add as an alternative (~)"), run: (ctx, a) => a.qc.addTerm(`~${ctx.tag}`) });
    ctxItem("tag", { label: t("Search for only this tag"), run: (ctx, a) => a.qc.setText(ctx.tag, { now: true }) });
    ctxItem("tag", { label: t("Copy the tag"), run: (ctx, a) => copyText(ctx.tag).then(() => a.toast(t("Copied."), "ok")) });
    ctxItem("tag", { label: t("Show in Tags"), run: (ctx, a) => a.emit("show-tag", ctx.tag) });
    app.on("show-tag", (name) => { app.store.set({ tagFocus: name }); app.emit("show-screen", "tags"); });
    app.on("live-keep", () => {
      const db = app.store.get("db") || "";
      if (!db.startsWith("live:")) return;
      fetchDatabase(app, { site: db.slice(5), query: app.store.get("query"), text: app.store.get("text"),
        order: app.store.get("livePlan")?.order || "newest" });
    });

    const dockOf = (ctx, a) => Object.entries(a.store.get("arrangement") || {}).find(([, ids]) => ids.includes(ctx.id))?.[0];
    const indexIn = (ctx, a) => (a.store.get("arrangement")?.[dockOf(ctx, a)] || []).indexOf(ctx.id);
    for (const [dock, label] of [["left", t("Move to the left side")], ["right", t("Move to the right side")], ["bottom", t("Move to the bottom")]]) {
      ctxItem("panel", { label, when: (ctx, a) => dockOf(ctx, a) !== dock, run: (ctx, a) => a.emit("panel-move", { id: ctx.id, dock }) });
    }
    ctxItem("panel", { label: t("Move up"), when: (ctx, a) => indexIn(ctx, a) > 0,
      run: (ctx, a) => a.emit("panel-move", { id: ctx.id, by: -1 }) });
    ctxItem("panel", { label: t("Move down"),
      when: (ctx, a) => indexIn(ctx, a) < (a.store.get("arrangement")?.[dockOf(ctx, a)] || []).length - 1,
      run: (ctx, a) => a.emit("panel-move", { id: ctx.id, by: 1 }) });
    ctxItem("panel", { label: t("Hide this panel"), run: (ctx, a) => a.emit("panel-move", { id: ctx.id, dock: null }) });
    ctxItem("panel", { separator: true });
    ctxItem("panel", { label: t("Save as a new layout…"), run: (ctx, a) => saveLayoutAs(a) });

    ctxItem("ledger-run", { label: t("Search what was saved here"), run: (ctx, a) => a.emit("ledger-list", { ...ctx, which: "obtained" }) });
    ctxItem("ledger-run", { label: t("Search what never landed"), run: (ctx, a) => a.emit("ledger-list", { ...ctx, which: "unobtained" }) });
    ctxItem("ledger-run", { label: t("Everything it wanted, as a list"), run: (ctx, a) => a.emit("ledger-list", { ...ctx, which: "selected" }) });
    ctxItem("ledger-run", { label: t("Copy the folder's path"), run: (ctx, a) => copyText(ctx.run).then(() => a.toast(t("Copied."), "ok")) });
    ctxItem("ledger-run", { label: t("Forget this folder's record…"), run: (ctx, a) => a.emit("ledger-forget", ctx) });

    const term = (ctx, a) => (a.store.get("terms") || [])[+ctx.index];
    const isTag = (ctx, a) => ["tag", "any", "exclude"].includes(term(ctx, a)?.kind);
    ctxItem("chip", { label: t("Change…"), run: (ctx, a) => openChipEditor(a, term(ctx, a), ctx.el) });
    for (const [kind, label] of [["tag", t("Required")], ["any", t("One of (~)")], ["exclude", t("Excluded")]]) {
      ctxItem("chip", { label, when: (ctx, a) => isTag(ctx, a) && term(ctx, a).kind !== kind,
        run: (ctx, a) => {
          const found = term(ctx, a);
          a.qc.replaceTerm(found.text, tagModes(found).find(([k]) => k === kind)[2]);
        } });
    }
    ctxItem("chip", { label: t("Move into a list…"), when: (ctx, a) => term(ctx, a)?.key === "id",
      run: (ctx, a) => moveIntoList(a, term(ctx, a)) });
    ctxItem("chip", { label: t("Remove"), run: (ctx, a) => a.qc.replaceTerm(term(ctx, a).text, "") });

    const listName = (ctx) => ctx.name;
    ctxItem("list", { label: t("Search only these posts"), run: (ctx, a) => a.qc.addTerm(listTerm(listName(ctx))) });
    ctxItem("list", { label: t("Leave these posts out"), run: (ctx, a) => a.qc.addTerm(listTerm(listName(ctx), true)) });
    ctxItem("list", { label: t("Open the file"), run: (ctx, a) => a.api.op("list_open", { name: listName(ctx) })
      .catch((err) => a.toast(err.message, "error")) });
    ctxItem("list", { label: t("Delete…"), run: async (ctx, a) => {
      const ok = await confirmDialog({ title: t("Delete the list “{name}”?", { name: listName(ctx) }), confirm: t("Delete it"),
        body: t("Its file is deleted. A linked file stays where it is, and only the link is removed.") });
      if (!ok) return;
      await a.api.op("list_delete", { name: listName(ctx) });
      a.emit("lists-changed");
    } });
    app.on("list-link", () => linkFile(app));
    app.on("list-from-files", () => listFromFiles(app));

    // The Filters panel's control for lists: the lists there are, as choices.
    // Several list: terms ask for posts in every one, which this control cannot say: then
    // it says what the search asks, and the search text is where it changes.
    app.registerWidget("lists", (field, value, onChange, a) => groupsNote(value)
      || CORE_WIDGETS.multiselect({ ...field, choices: (a.store.get("lists") || []).map((l) => l.name) },
        value, onChange, a));

    ctxItem("saved", { label: t("Open"), run: async (ctx, a) => {
      const s = (a.store.get("savedSearches") || []).find((x) => x.name === ctx.name);
      if (s) openSaved(a, s);
    } });
    ctxItem("saved", { label: t("Delete"), run: async (ctx, a) => {
      const s = (a.store.get("savedSearches") || []).find((x) => x.name === ctx.name);
      if (s) await deleteSaved(a, s);
    } });

    const job = (ctx, a) => (a.store.get("jobs") || []).find((j) => j.id === +ctx.id);
    ctxItem("job", { label: t("Open the folder"), when: (ctx, a) => !!job(ctx, a)?.folder,
      run: (ctx, a) => openJobFolder(a, +ctx.id) });
    ctxItem("job", { label: t("Copy the folder's path"), when: (ctx, a) => !!job(ctx, a)?.folder,
      run: (ctx, a) => copyText(job(ctx, a).folder).then(() => a.toast(t("Copied."), "ok")) });
    ctxItem("job", { label: (ctx, a) => (job(ctx, a)?.state === "done" ? t("Run again") : t("Resume")),
      when: (ctx, a) => !["running", "queued"].includes(job(ctx, a)?.state) && job(ctx, a)?.can_rerun,
      run: (ctx, a) => resumeJob(a, +ctx.id) });
    ctxItem("job", { label: t("Stop"), when: (ctx, a) => ["running", "queued"].includes(job(ctx, a)?.state),
      run: (ctx, a) => a.api.op("job_cancel", { id: +ctx.id }) });
    ctxItem("job", { label: t("Remove from the panel"), when: (ctx, a) => !["running", "queued"].includes(job(ctx, a)?.state),
      run: (ctx, a) => a.emit("job-forget", +ctx.id) });

    const database = (ctx, a) => (a.store.get("databases") || []).find((d) => d.name === ctx.name);
    ctxItem("database", { label: t("Open in the Workbench"),
      when: (ctx, a) => database(ctx, a)?.built && ctx.name !== a.store.get("db"), run: (ctx, a) => a.emit("use-db", ctx.name) });
    ctxItem("database", { label: t("Open the folder"), run: (ctx, a) => a.api.op("reveal", { db: ctx.name, folder: "database" })
      .catch((err) => a.toast(err.message, "error")) });
    ctxItem("database", { label: t("Rebuild everything…"),
      when: (ctx, a) => database(ctx, a)?.built && !database(ctx, a)?.busy && !database(ctx, a)?.status?.source,
      run: (ctx, a) => rebuildEverything(a, ctx.name) });
    ctxItem("database", { label: t("Copy the folder's path"),
      run: (ctx, a) => copyText(database(ctx, a)?.root || "").then(() => a.toast(t("Copied."), "ok")) });
    ctxItem("database", { label: t("Forget…"), when: (ctx, a) => !database(ctx, a)?.busy, run: async (ctx, a) => {
      const ok = await confirmDialog({ title: t("Forget {name}?", { name: ctx.name }), confirm: t("Forget it"),
        body: t("The app stops offering it. Nothing is deleted: add the folder again to bring it back.") });
      if (!ok) return;
      try {
        await a.api.op("database_forget", { name: ctx.name });
        a.emit("databases-changed", { forgot: ctx.name });
      } catch (err) { a.toast(err.message, "error"); }
    } });

    ctxItem("collection", { label: t("Open the folder"), run: (ctx, a) => a.api.op("reveal",
      { db: a.store.get("db"), profile: ctx.name }).catch((err) => a.toast(err.message, "error")) });
    ctxItem("collection", { label: t("Delete…"), run: (ctx, a) => a.emit("collection-delete", ctx.name) });

    ctxItem("batch", { label: t("Open the folder"), run: (ctx, a) => a.emit("batch-reveal", ctx) });
    ctxItem("batch", { label: t("Rename…"), when: (ctx) => !!ctx.batch,
      why: (ctx, a) => whyNotRenamed(a.store.get("jobs"), ctx.folder), run: (ctx, a) => a.emit("batch-rename", ctx) });
    ctxItem("batch", { label: t("Change the folder…"), run: (ctx, a) => a.emit("batch-folder", ctx) });
    ctxItem("batch", { label: t("Change the search…"), run: (ctx, a) => a.emit("batch-search", ctx) });
    ctxItem("batch", { label: t("Open in the Workbench"), when: (ctx) => !!ctx.text,
      run: (ctx, a) => a.emit("batch-open", ctx) });
    ctxItem("batch", { label: t("Remove from the collection"), when: (ctx) => !!ctx.batch,
      run: (ctx, a) => a.emit("batch-remove", ctx) });

    // -- tooltips and settings ------------------------------------------------------------
    app.registerTooltips("registries", (key) => {
      const [kind, name] = key.split(/:(.*)/s);
      if (kind === "filter") return filterTip(app, name);
      if (kind === "metatag") return app.catalog?.metatags.find((m) => m.name === name)?.help;
      if (kind === "op") return app.store.get("info")?.operations.find((o) => o.name === name)?.help;
      if (kind === "query" && name === "sort_by") {
        return t("How the results are ordered. In the search, e.g. order:score, order:date or order:random.");
      }
      return null;
    });

    TILE_LABELS.forEach((label) => app.registerTileLabel({ ...label, label: t(label.label),
      help: label.help && t(label.help) }));

    app.registerSetting({ id: "keys", section: "keyboard", sectionLabel: t("Keyboard"), type: "custom",
      label: t("Keyboard shortcuts"), render: keyboardSection });
    app.registerSetting({ id: "search_delay", label: t("Search after a pause of"), type: "range", min: 0, max: 5000,
      step: 100, unit: "ms", help: t("How long to wait after you stop typing before searching. Enter searches at once.") });
    app.registerSetting({ id: "tile_size", label: t("Thumbnail size"), type: "range", min: 90, max: 400, step: 10,
      unit: "px", help: t("How large the grid's thumbnails are.") });
    app.registerSetting({ id: "page_size", label: t("Posts per page"), type: "range", min: 20, max: 300, step: 20,
      help: t("How many posts are fetched at a time as you scroll.") });
    app.registerSetting({ id: "tooltip_delay", label: t("Tooltip delay"), type: "range", min: 0, max: 1500, step: 50,
      unit: "ms", help: t("How long to hover before a tooltip shows.") });
    app.registerSetting({ id: "threads", section: "performance", order: 10, label: t("Threads per search"), type: "range", min: 1,
      max: Math.max(4, navigator.hardwareConcurrency || 8), step: 1, restart: true,
      help: t("More threads search faster but hold more memory at once. The same searches of a large site " +
        "take about 1.2 GB at 4 threads and 1.9 GB at 16.") });
    app.registerSetting({ id: "cache_mb", section: "performance", order: 11, label: t("Kept for repeated searches"), type: "range",
      min: 32, max: 2048, step: 32, unit: "MB", restart: true,
      help: t("Memory each database keeps so that going back to a search is instant.") });
    app.registerSetting({ id: "thumbnail_cache_mb", section: "performance", order: 12, label: t("Thumbnails kept on disk"),
      type: "range", min: 64, max: 16384, step: 64, unit: "MB",
      help: t("Each database's cached thumbnails. Past this, the ones shown least recently are deleted, to be fetched again when needed.") });
  },
};
