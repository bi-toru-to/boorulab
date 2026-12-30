// The Sources screen: the databases the app opens and where their posts come from.
// Build one from the export files a site lists, add a folder (exports to build, or a
// database built before), make one from a site's API, and bring any of them up to date
// using whatever its site offers. A database is a site's records: each post's tags and details
// as of a date, and no images or videos. Which site offers what is each site's profile:
// nothing here names a site. "Sites and accounts" keeps the API keys those requests
// use: a key goes to the server once and is never shown again, only where it is kept.

import { h, num, bytes, fill } from "./core/dom.js";
import { openDialog, confirmDialog } from "./core/dialog.js";
import { folderField, more } from "./core/form.js";
import { loadingBar, setLoading, jobItem } from "./workbench/panels.js";
import { tryFirstSite } from "./workbench/sites.js";

import { N_, t } from "./core/i18n.js";
const ACCOUNTS = "\u0000accounts"; // the list entry for sites and accounts
const KINDS = { posts: N_("Posts"), tags: N_("Tags"), pools: N_("Pools"), tag_aliases: N_("Tag aliases") };
/** The exports a build needs that a folder lacks, in words. */
const lacking = (status) => ["posts", "tags"].filter((k) => !status.exports?.[k]).map((k) => t(KINDS[k]));
/** What a database is, said wherever one is made: the same words as the server's. */
const HOLDS = N_("A database holds each post's tags and details as they were when the site wrote its exports. " +
  "It holds no images or videos: those are downloaded only when you save posts.");
/** The day of a recorded moment, as this computer's clock has it: "2026-12-20". */
function localDay(moment) {
  const at = new Date(moment);
  if (Number.isNaN(at.getTime())) return String(moment).slice(0, 10);
  const two = (n) => String(n).padStart(2, "0");
  return `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}`;
}

/** A table's name in words: the four every site has by their label, any other as it is. */
const tableName = (table) => (KINDS[table] ? t(KINDS[table]) : table.replace(/_/g, " "));
/** Why a site's key in use is not sent, in words, or "": held to another address than
 * the site's API, or kept with one that is no address (a site's row says which). */
const keyNotSent = (site) => site.key_for
  ? t("This key isn't sent: it was stored for {stored}, and {site}'s API is now {host}. If {host} is meant, store the key again with “Change the key…”.",
    { stored: site.key_for, site: site.title, host: site.api_host })
  : site.key_bad_host
    ? t("This key isn't sent: the address kept with it, “{kept}”, is not an address. Store the key again with “Change the key…”.",
      { kept: site.key_bad_host })
    : "";

export async function loadDatabases(app) {
  const r = await app.api.op("databases");
  app.store.set({ databases: r.databases });
  return r;
}

export function sourcesScreen(container, app) {
  const listBody = h("div");
  const detailBody = h("div");
  const list = h("nav.master-list", { "aria-label": t("Databases") }, loadingBar(), listBody);
  const detail = h("section.master-detail", { "aria-live": "polite" }, loadingBar(), detailBody);
  container.append(h("div.master", list, detail));
  let selected = app.store.get("db") || null;
  let sites = null;

  const busy = async (el, work) => {
    setLoading(el, true);
    try { return await work(); } finally { setLoading(el, false); }
  };

  const drawList = () => {
    const dbs = app.store.get("databases") || [];
    // With no database yet, nothing is selected: the detail then says how to start.
    if (selected !== ACCOUNTS && !dbs.some((d) => d.name === selected)) selected = dbs[0]?.name ?? null;
    fill(listBody, h("h2.screen-title", t("Databases")),
      // The first screen anyone sees: what this is, before what to do.
      dbs.length ? null : h("p", t("BooruLab keeps a booru's catalogue on your disk: every post's tags and details, " +
        "as of a date. You search and filter it, then save the images and videos you want.")),
      dbs.length ? null : tryFirstSite(app),
      dbs.length ? null : h("p.muted", t("None yet. Build one from a site's exports, add a folder that holds exports " +
        "or a database, or fetch one through a site's API.")),
      h("ul.plain.master-items", dbs.map((d) => h("li", { dataset: { context: "database", name: d.name } },
        h("button.master-item", { type: "button", "aria-current": String(d.name === selected),
          "data-tip": d.root, onclick: () => { selected = d.name; drawList(); drawDetail(); } },
        h("span.master-name", d.name, d.name === app.store.get("db") ? h("span.badge", t("open")) : null),
        h("span.muted", d.busy ? `${d.busy}…` : d.built ? `${d.title || d.site || "built"}${d.posts ? `, ${num(d.posts)} posts` : ""}`
          : d.status?.exports?.posts ? t("Exports, not built yet") : t("Nothing to build yet")))))),
      h("div.stack.master-actions",
        // Three ways to a database, by what you have: a site's own export files, a
        // folder of yours, or a search. None of them downloads an image or a video.
        (sites || []).some((x) => x.export_list) ? h("button.button", { type: "button", onclick: () => downloadDatabase(app),
          "data-tip": t("Download the export files a site lists and build a database from them: every post's tags " +
            "and details. No images or videos are downloaded.") }, t("Build from a site's exports…")) : null,
        h("button.button", { type: "button", onclick: () => addDatabase(app),
          "data-tip": t("A folder holding export files you downloaded yourself (posts, tags…) or a database built before. " +
            "Nothing is downloaded.") }, t("Add a folder…")),
        h("button.button", { type: "button", onclick: () => fetchDatabase(app),
          "data-tip": t("Make a new database by running a search through a site's API: the tags and details of the " +
            "posts it finds. No images or videos are downloaded.") }, t("Fetch from a site…"))),
      h("ul.plain.master-items.master-foot", h("li", h("button.master-item", { type: "button",
        "aria-current": String(selected === ACCOUNTS), onclick: () => { selected = ACCOUNTS; drawList(); drawDetail(); } },
      h("span.master-name", t("Sites and accounts")), h("span.muted", t("API keys, and what each site offers"))))));
  };

  const drawDetail = () => (selected === ACCOUNTS ? drawAccounts() : drawDatabase());

  const drawDatabase = () => {
    const d = (app.store.get("databases") || []).find((x) => x.name === selected);
    if (!d) {
      // Which sites publish exports, and where, is each site's profile: none is named here.
      const publishing = (sites || []).filter((x) => x.exports);
      fill(detailBody, h("div.empty", h("p", t("Add a database to start.")),
        h("p.muted", t("A site that publishes its records as export files: build its database from them here, or " +
          "download the export files yourself into a folder and add that. Sites without exports are fetched " +
          "through their API.")),
        publishing.length ? h("ul.plain.stack", publishing.map((x) =>
          h("li", h("p.muted", h("strong", x.title || x.name), x.description ? ` — ${x.description}` : ""),
            x.export_list ? h("button.button.primary-soft", { type: "button", onclick: () => downloadDatabase(app, { site: x.name }),
              "data-tip": t("Download the export files {site} lists and build a database from them. " +
                "No images or videos are downloaded.", { site: x.title || x.name }) },
            t("Build {site}'s database…", { site: x.title || x.name })) : null))) : null,
        h("p.muted", t(HOLDS))));
      if (!sites) app.api.op("sites").then((list) => { sites = list; drawList(); drawDetail(); }, () => {});
      return;
    }
    const s = d.status || {};
    const exports = s.exports || {};
    const hasExports = !!(exports.posts && exports.tags);
    const site = (sites || []).find((x) => x.name === d.site);
    const current = d.name === app.store.get("db");
    const job = (op) => app.api.op(op, { db: d.name }).then(
      () => app.toast(t("Started. Its progress shows below and in Jobs."), "ok"),
      (err) => app.toast(err.message, "error"));

    const actions = [];
    if (d.built && !current) {
      actions.push(h("button.button.primary", { type: "button", onclick: () => app.emit("use-db", d.name) }, t("Open in the Workbench")));
    }
    // Up to date, there is nothing to build: "Rebuild everything" is on the right-click menu.
    if (hasExports && !s.source && (!d.built || (s.stale || []).length)) {
      actions.push(h("button.button", { type: "button", disabled: !!d.busy, onclick: () => job("database_build"),
        "data-tip": d.built ? t("Rebuild the tables whose exports changed. Building reads the whole export: " +
          "minutes for a large site, and the database is closed meanwhile.") : t("Turn the exports into the database the app searches.") },
      d.built ? t("Rebuild what changed") : t("Build")));
    }
    // One way to bring any database up to date, whatever its site offers: its dialog
    // asks, and says what it would do before anything is done.
    if (d.built && (site?.api || site?.export_list)) {
      actions.push(h("button.button", { type: "button", disabled: !!d.busy, onclick: () => updateDatabase(app, d),
        "data-tip": t("Bring this database up to date with its site: posts' tags and details, never images or videos. " +
          "It says what it would do first.") }, t("Update…")));
    }
    actions.push(h("button.button", { type: "button", onclick: () => reveal(d.name) }, t("Open the folder")),
      h("button.button", { type: "button", disabled: !!d.busy, onclick: () => forget(d.name),
        "data-tip": t("Stop offering this database. Its files stay where they are.") }, t("Forget…")));

    const notes = [];
    if (s.error) notes.push(h("p.error", s.error));
    if (s.site_note) notes.push(h("p.muted", t("Site: {site} ({note}).", { site: s.site, note: s.site_note })));
    if ((s.stale || []).length && !s.source) {
      notes.push(h("p.warn", t("These exports differ from the ones the database was built from: {exports}. " +
        "Rebuilding brings it up to date. Until then, it searches the earlier ones.",
      { exports: s.stale.map((k) => (KINDS[k] ? t(KINDS[k]) : k)).join(", ") })));
    }
    // Not while a job is at work on this database: a download may be bringing those files.
    if (!d.built && !s.source && lacking(s).length && !d.busy) {
      notes.push(h("p.warn", t("Not here yet: {exports}. Put the site's export files in this folder, " +
        "or in its exports or samples subfolder, then build.", { exports: lacking(s).join(", ") })));
      if ((sites || []).some((x) => x.export_list)) {
        notes.push(h("p", h("button.button", { type: "button", onclick: () => downloadDatabase(app, { path: d.root, name: d.name }),
          "data-tip": t("Download the export files a site lists into this folder, and build. " +
            "No images or videos are downloaded.") }, t("Download them from a site…"))));
      }
    }
    // How old what it holds is: a database is the site's records as of a day, the one
    // of the export it was built from, whatever newer files lie beside it.
    const asOf = d.built && !s.source && s.as_of
      ? t("{site}'s tags and details as of {date}.", { site: site?.title || d.site || d.name, date: s.as_of }) : "";
    const since = d.built && s.topped_up
      ? t("Newer posts' tags and details were added through the API on {date}.", { date: localDay(s.topped_up) }) : "";

    const jobs = (app.store.get("jobs") || []).filter((j) => j.folder && samePath(j.folder, d.root));
    const latest = jobs.sort((a, b) => b.id - a.id)[0];

    fill(detailBody,
      h("header.detail-head", h("div.detail-title", h("h2.screen-title", d.name), h("div.button-row", actions)),
        h("p.muted", site ? `${site.title}. ` : "", h("code", d.root)),
        asOf || since ? h("p.as-of", [asOf, since].filter(Boolean).join(" ")) : null),
      notes,
      latest ? h("ul.jobs.inline-job", jobItem(app, latest)) : null,
      s.source ? h("p", t("Fetched through the site's API into "), h("code", s.source), ".")
        : h("table.table.compact",
          h("caption", t("Exports, as downloaded")),
          h("thead", h("tr", ["", t("File"), t("Size"), t("Dated")].map((label) => h("th", { scope: "col" }, label)))),
          h("tbody", Object.keys(KINDS).map((kind) => {
            const e = exports[kind];
            return h("tr", h("th", { scope: "row" }, t(KINDS[kind])),
              h("td", e ? h("span", { "data-tip": e.path }, e.name) : h("span.muted", kind === "posts" || kind === "tags" ? t("not found (needed)") : t("not found"))),
              h("td.num", e ? bytes(e.size) : ""), h("td", e?.date || ""));
          }))),
      d.built ? h("table.table.compact",
        h("caption", t("Built")),
        h("thead", h("tr", [t("Table"), t("Rows"), t("Size")].map((label) => h("th", { scope: "col" }, label)))),
        h("tbody", Object.entries(s.built || {}).filter(([, b]) => b.exists).map(([name, b]) =>
          h("tr", h("th", { scope: "row" }, name.replace(".parquet", "").replace(/_/g, " ")),
            h("td.num", num(b.rows)), h("td.num", bytes(b.size)))))) : null);
  };

  const drawAccounts = async () => {
    if (!sites) {
      try { sites = await busy(detail, () => app.api.op("sites")); } catch (err) {
        fill(detailBody, h("p.error", err.message));
        return;
      }
    }
    fill(detailBody, h("h2.screen-title", t("Sites and accounts")),
      h("p.muted", t("Keys are kept in the system keychain when there is one, or else in a file in your config folder. " +
        "They are never kept in a database, a collection or the address bar. The app shows where a key is, " +
        "never the key itself.")),
      h("ul.plain.site-cards", sites.map((s) => {
        const used = s.accounts.find((a) => a.used);
        return h("li.site-card",
          h("div.site-card-head", h("strong", s.title),
            h("span.chips-inline", s.exports ? h("span.pill", t("Exports")) : null, s.api ? h("span.pill", "API") : null,
              s.requires_auth ? h("span.pill.warn-pill", t("Account needed")) : null)),
          h("p.muted", s.description),
          s.api && !s.keys ? h("p", t("{site} answers anyone: it takes no key.", { site: s.title })) : null,
          s.api && s.keys ? [
            h("p", used ? t("Key in use: from the {source} ({where}).", { source: used.source, where: used.where })
              : s.requires_auth ? t("No key stored: {site} answers only an account's requests.", { site: s.title })
                : t("No key stored: requests go without an account.")),
            keyNotSent(s) ? h("p.warn", keyNotSent(s)) : null,
            s.accounts.some((a) => a.partial) ? h("p.warn", t("Only half of the login and key is set in the environment.")) : null,
            s.accounts.filter((a) => a.unreadable).map((a) => h("p.warn",
              t("The {source} could not be read, so a key it may hold is not used: {where}.", { source: a.source, where: a.where }))),
            used?.source === "file" && s.accounts.some((a) => a.unreadable && a.source === "keychain") // i18n: code
              ? h("p.warn", t("If the keychain holds an older key, that one is used first once it opens: remove the key then, and add this one again.")) : null,
            h("div.button-row.start",
              h("button.button", { type: "button", onclick: () => setKey(s) }, used ? t("Change the key…") : t("Add a key…")),
              used ? h("button.button", { type: "button", onclick: () => testKey(s) }, t("Test")) : null,
              s.accounts.some((a) => a.set && a.source !== "environment")
                ? h("button.button", { type: "button", onclick: () => clearKey(s) }, t("Remove…")) : null),
            s.key_help ? h("p.field-help", t("Where to make a key: {where}", { where: s.key_help })) : null,
          ] : null);
      })));
  };

  const setKey = (site) => {
    const login = h("input.input", { "aria-label": site.login_label, autocomplete: "off", required: true, spellcheck: false });
    const key = h("input.input", { type: "password", "aria-label": t("API key"), autocomplete: "new-password", required: true });
    const store = h("select.select", { "aria-label": t("Keep it in") },
      h("option", { value: "auto" }, t("The system keychain, else the file")),
      h("option", { value: "file" }, t("The credentials file in the config folder")));
    let dialog = null;
    const form = h("form.stack", { onsubmit: async (event) => {
      event.preventDefault();
      try {
        const r = await app.api.op("account_set", { site: site.name, login: login.value.trim(),
          api_key: key.value, store: store.value });
        key.value = "";
        dialog.close();
        sites = null;
        drawAccounts();
        app.toast(t("Kept in {where}.", { where: r.stored_in }), "ok");
      } catch (err) { app.toast(err.message, "error"); }
    } },
    site.moved_from ? h("p.warn", t("{site} is not the built-in site: {file} moved its API from {from} to {host}. Add a key only if you trust that file.",
      { site: site.title, file: site.file || t("a site module"), from: site.moved_from, host: site.api_host })) : null,
    h("p.field-help", t("The key is sent to {host} only.", { host: site.api_host })),
    h("div.field", h("label.field-label", site.login_label[0].toUpperCase() + site.login_label.slice(1)), login),
    h("div.field", h("label.field-label", t("API key")), key),
    h("div.field", h("label.field-label", t("Keep it in")), store),
    site.key_help ? h("p.field-help", t("Where to make one: {where}", { where: site.key_help })) : null,
    h("div.button-row", h("button.button.primary", { type: "submit" }, t("Keep the key"))));
    dialog = openDialog({ title: t("{site} account", { site: site.title }), size: "s", body: form, onClose: () => { key.value = ""; } });
  };

  const testKey = async (site) => {
    try {
      const r = await busy(detail, () => app.api.op("account_test", { site: site.name }));
      app.toast(r.term_limit ? t("{site} accepted the key. This account may search {n} tags at once.", { site: site.title, n: r.term_limit })
        : t("{site} accepted the key.", { site: site.title }), "ok");
    } catch (err) {
      // A key the app knows is not sent is refused before any request: said in the
      // app's words, which name its button, not the command line's.
      const known = ["AuthError", "ConfigError"].includes(err.payload?.type) && keyNotSent(site); // i18n: code
      app.toast(known || err.message, "error");
    }
  };

  const clearKey = async (site) => {
    const ok = await confirmDialog({ title: t("Remove the {site} key?", { site: site.title }), confirm: t("Remove"),
      body: t("It is deleted from the keychain and the credentials file. A key set in the environment stays.") });
    if (!ok) return;
    try {
      await app.api.op("account_clear", { site: site.name });
    } catch (err) { app.toast(err.message, "error"); } // the file's copy may be gone all the same
    sites = null;
    drawAccounts();
  };

  const reveal = (name) => app.api.op("reveal", { db: name, folder: "database" }).catch((err) => app.toast(err.message, "error"));

  const forget = async (name) => {
    const ok = await confirmDialog({ title: t("Forget {name}?", { name }), confirm: t("Forget it"),
      body: t("The app stops offering it. Nothing is deleted: add the folder again to bring it back.") });
    if (!ok) return;
    try {
      await app.api.op("database_forget", { name });
      app.emit("databases-changed", { forgot: name });
    } catch (err) { app.toast(err.message, "error"); }
  };

  const offs = [
    app.store.on("databases", () => { drawList(); if (selected !== ACCOUNTS) drawDetail(); }),
    app.store.on("jobs", () => { if (selected !== ACCOUNTS) drawDatabase(); }),
    app.on("database-select", (name) => { selected = name; drawList(); drawDetail(); }),
  ];
  return {
    show() {
      busy(list, () => loadDatabases(app)).catch((err) => app.toast(err.message, "error"));
      if (!sites) app.api.op("sites").then((s) => { sites = s; drawList(); drawDetail(); }).catch(() => {});
    },
    destroy() { offs.forEach((off) => off()); },
  };
}

/** Whether two folder paths name the same folder, however written. */
export function samePath(a, b) {
  const norm = (p) => p.replace(/[\\/]+$/, "").replace(/\\/g, "/").toLowerCase();
  return norm(a) === norm(b);
}

/** Add a folder: what is in it is checked as you choose it. */
export function addDatabase(app) {
  const name = h("input.input", { "aria-label": t("Name"), maxlength: 60, placeholder: t("Its site's name") });
  const found = h("div.check-result", { "aria-live": "polite" });
  const addButton = h("button.button.primary", { type: "submit", disabled: true }, t("Add"));
  let checked = null;
  const check = async () => {
    const path = folder.input.value.trim();
    checked = null;
    addButton.disabled = true;
    if (!path) { fill(found); return; }
    fill(found, h("p.muted", t("Looking…")));
    try {
      const r = await app.api.op("database_check", { path });
      checked = r;
      const s = r.status;
      if (!name.value.trim()) name.placeholder = r.name;
      const exports = Object.keys(s.exports || {}).map((k) => (KINDS[k] ? t(KINDS[k]) : k));
      const built = Object.values(s.built || {}).some((b) => b.exists);
      fill(found,
        built ? h("p.ok", t("A {site} database, built: ready to search.", { site: s.site || "" })) :
          exports.length ? h("p", s.detected_site
            ? t("Exports found ({exports}), read as {site}.",
              { exports: exports.join(", "), site: s.detected_site })
            : t("Exports found ({exports}).", { exports: exports.join(", ") })) :
            [h("p.warn", t("Nothing here yet: no exports and no database. You can still add it and put the exports in later.")),
              h("p", h("button.button", { type: "button", onclick: () => { dialog.close(); downloadDatabase(app, { path: r.path }); },
                "data-tip": t("Download the export files a site lists into this folder, and build. " +
                  "No images or videos are downloaded.") }, t("Download a site's exports into it…")))],
        !built && exports.length && lacking(s).length ? h("p.warn", t("A build also needs: {exports}.",
          { exports: lacking(s).join(", ") })) : null);
      addButton.disabled = false;
      addButton.textContent = !built && s.exports?.posts && s.exports?.tags ? t("Add and build") : t("Add");
    } catch (err) { fill(found, h("p.error", err.message)); }
  };
  const folder = folderField(app, { label: t("Folder"), placeholder: "D:/boorus/e621" });
  folder.input.addEventListener("change", check);
  let dialog = null;
  const form = h("form.stack", { onsubmit: async (event) => {
    event.preventDefault();
    if (!checked) return;
    try {
      const r = await app.api.op("database_add", { path: checked.path, name: name.value.trim() });
      dialog.close();
      app.emit("databases-changed", { added: r.name });
      const s = checked.status;
      const built = Object.values(s.built || {}).some((b) => b.exists);
      if (!built && s.exports?.posts && s.exports?.tags) {
        await app.api.op("database_build", { db: r.name });
        app.toast(t("Added {name}; building it. Progress shows in Sources and Jobs.", { name: r.name }), "ok");
      } else app.toast(t("Added {name}.", { name: r.name }), "ok");
    } catch (err) { app.toast(err.message, "error"); }
  } }, folder.element, found,
  h("div.field", h("label.field-label", t("Name")), name),
  h("div.button-row", addButton));
  dialog = openDialog({ title: t("Add a folder"), size: "s", body: form });
}

/** Make a new database from a site's API. `from` fills it in from a live search:
 * {site, query, text, order} -- the query is sent as the live search sent it. */
export async function fetchDatabase(app, from = null) {
  let sites;
  try { sites = (await app.api.op("sites")).filter((s) => s.api); } catch (err) { app.toast(err.message, "error"); return; }
  const site = h("select.select", { "aria-label": t("Site"), disabled: !!from },
    sites.map((s) => h("option", { value: s.name, selected: s.name === from?.site }, s.title)));
  const search = h("input.input", { "aria-label": t("Search"), placeholder: t("rating:general forest"), spellcheck: false,
    value: from ? from.text : "", readonly: !!from });
  const order = h("select.select", { "aria-label": t("Order") },
    h("option", { value: "newest", selected: from?.order !== "oldest" }, t("Newest first")),
    h("option", { value: "oldest", selected: from?.order === "oldest" }, t("Oldest first")));
  const limit = h("input.input", { type: "number", min: 1, value: 1000, "aria-label": t("Posts at most") });
  const name = h("input.input", { "aria-label": t("Name"), maxlength: 60 });
  const counts = h("select.select", { "aria-label": t("Tag counts") },
    h("option", { value: "site" }, t("Ask the site (accurate, but more requests)")),
    h("option", { value: "local" }, t("Count within these posts (no extra requests)")));
  const pools = h("input", { type: "checkbox", checked: true });
  const aliases = h("input", { type: "checkbox" });
  const note = h("div", { "aria-live": "polite" });
  const folder = folderField(app, { label: t("Folder for the new database"), placeholder: t("An empty folder") });
  const describe = () => {
    const s = sites.find((x) => x.name === site.value);
    name.placeholder = s?.name || "";
    const used = s?.accounts.find((a) => a.used);
    fill(note, s?.bulk_note ? h("p.field-help", s.bulk_note) : null,
      s?.requires_auth && !used ? h("p.warn", t("{site} answers only an account's requests: add its key in Sources > Sites and accounts first.",
          { site: s.title })) : null,
      s && keyNotSent(s) ? h("p.warn", t("The {site} key isn't sent: Sources > Sites and accounts says why.", { site: s.title })) : null,
      h("p.field-help", from ? t("The live search's terms: the site is asked what it can filter, the rest is checked on " +
        "each page. Requests go one at a time, no faster than the site asks.")
        : t("The search is the site's own syntax. Requests go one at a time, no faster than the site asks.")));
  };
  site.addEventListener("change", describe);
  describe();
  let dialog = null;
  const form = h("form.stack", { onsubmit: async (event) => {
    event.preventDefault();
    try {
      await app.api.op("database_fetch", { site: site.value, path: folder.input.value.trim(), name: name.value.trim(),
        ...(from ? { query: from.query } : { search: search.value.trim() }), order: order.value,
        limit: Number(limit.value) || null, tag_counts: counts.value,
        pools: pools.checked, aliases: aliases.checked });
      dialog.close();
      app.toast(t("Fetching. Progress shows in Jobs, and the database opens in Sources when it is built."), "ok");
    } catch (err) { app.toast(err.message, "error"); }
  } },
  h("div.field-row", h("div.field", h("label.field-label", t("Site")), site),
    h("div.field", h("label.field-label", t("Posts at most")), limit)),
  h("div.field", h("label.field-label", { "data-tip": from
    ? t("The live search's own terms. The site is asked for what it can filter, and the rest is checked on each page.")
    : t("The site's own search syntax.") }, t("Search")), search),
  folder.element,
  h("div.field", h("label.field-label", t("Name")), name),
  h("p.field-help", t("The database holds the tags and details of the posts found, as the site gives them now. " +
    "It holds no images or videos: those are downloaded only when you save posts.")),
  more(t("More fetch options"), false,
    h("div.field-row", h("div.field", h("label.field-label", { "data-tip": t("Oldest first starts from the site's first " +
      "posts, so a limit keeps the oldest.") }, t("Order")), order),
    h("div.field", h("label.field-label", t("Tag counts")), counts)),
    h("label.check", pools, t("Pools the posts are in")),
    h("label.check", aliases, t("Tag aliases"))),
  note,
  h("div.button-row", h("button.button.primary", { type: "submit" }, t("Fetch and build"))));
  dialog = openDialog({ title: from ? t("Keep these posts") : t("Fetch from a site"), size: "m", body: form });
}

/** The export files a plan lists, as a table: what each is, its size and date, and
 * whether it is to download or here already. */
function exportsTable(plan) {
  return h("table.table.compact",
    h("caption", t("Export files {site} lists", { site: plan.title })),
    h("thead", h("tr", ["", t("Size"), t("Dated"), ""].map((label) => h("th", { scope: "col" }, label)))),
    h("tbody", plan.files.map((f) => h("tr", h("th", { scope: "row" }, tableName(f.table)),
      h("td.num", f.size === null ? t("not given") : bytes(f.size)), h("td", f.date),
      h("td.muted", f.present ? t("already here") : t("to download"))))));
}

/** What a plan needs and what is wrong with it, in lines: `stop` says it cannot go ahead. */
function planNotes(plan) {
  const out = [];
  let stop = false;
  for (const table of ["posts", "tags"]) {
    if (plan.refused[table]) {
      out.push(h("p.error", t("{site}'s list gives its {table} file in a way that is refused: {why}",
        { site: plan.title, table: tableName(table), why: plan.refused[table] })));
      stop = true;
    } else if (plan.missing.includes(table)) {
      out.push(h("p.error", t("{site}'s list has no {table} file now. Ask again later.", { site: plan.title, table: tableName(table) })));
      stop = true;
    }
  }
  for (const [table, why] of Object.entries(plan.refused)) {
    if (table === "posts" || table === "tags") continue; // i18n: code
    out.push(h("p.warn", t("{site}'s list gives its {table} file in a way that is refused, so it is left out: {why}",
      { site: plan.title, table: tableName(table), why })));
  }
  if (plan.mixed_dates) {
    out.push(h("p.warn", t("The posts and the tags are of different days: the site may be writing today's files. " +
      "Asking again later gives one day's set.")));
  }
  if (plan.download_bytes > 0 || plan.unsized.length) {
    out.push(h("p", t("{size} of export files to download.", { size: bytes(plan.download_bytes) }),
      plan.saved_bytes > 0 ? ` ${t("{saved} of that is saved already, from an earlier try.", { saved: bytes(plan.saved_bytes) })}` : "",
      plan.free === null ? "" : " " + (plan.build_bytes
        ? t("With the build that needs about {needed}; {free} is free there.", { needed: bytes(plan.needed), free: bytes(plan.free) })
        : t("{free} is free there.", { free: bytes(plan.free) }))));
    if (plan.enough_space === false) {
      out.push(h("p.error", t("Not enough free space there for these files and the build.")));
      stop = true;
    }
  }
  return { notes: out, stop };
}

/** Once a job that makes a database has started, show its card: the job opens the
 * folder as its first step, so the list is asked until it is there. */
async function showWhenOpen(app, folder) {
  for (let tries = 0; tries < 12; tries += 1) {
    const { databases } = await loadDatabases(app);
    const made = databases.find((d) => samePath(d.root, folder));
    if (made) { app.emit("database-select", made.name); return; }
    await new Promise((done) => { setTimeout(done, 250); });
  }
}

/** Build a database from the export files a site lists: download them, build, and add
 * newer posts' tags and details through the site's API. `preset` fills it in: {site, path, name} --
 * a folder open already keeps its name. Nothing is asked of a site until this opens. */
export async function downloadDatabase(app, preset = {}) {
  let sites;
  try { sites = (await app.api.op("sites")).filter((s) => s.export_list); } catch (err) { app.toast(err.message, "error"); return; }
  if (!sites.length) { app.toast(t("No site here lists its export files."), "error"); return; }
  const site = h("select.select", { "aria-label": t("Site") },
    sites.map((s) => h("option", { value: s.name, selected: s.name === preset.site }, s.title)));
  const name = h("input.input", { "aria-label": t("Name"), maxlength: 60, value: preset.name || "", disabled: !!preset.name });
  const folder = folderField(app, { label: preset.name ? t("Folder") : t("Folder for the new database"),
    value: preset.path || "", placeholder: t("An empty folder") });
  const found = h("div.check-result", { "aria-live": "polite" });
  const topup = h("input", { type: "checkbox", checked: true });
  const topupLabel = h("span");
  const topupRow = h("label.check", topup, topupLabel);
  const tables = h("div.stack");
  const options = more(t("More options"), false, h("p.field-help", t("Export files to download besides the posts and the tags:")), tables);
  const go = h("button.button.primary", { type: "submit", disabled: true }, t("Download the exports and build"));
  let asked = 0;
  let listed = null;
  const ask = async () => {
    const mine = asked += 1;
    const chosen = sites.find((s) => s.name === site.value);
    if (!preset.name) name.placeholder = chosen.name;
    go.disabled = true;
    listed = null;
    topupRow.hidden = true;
    options.hidden = true;
    fill(found, h("p.muted", t("Asking {site} for its list…", { site: chosen.title })));
    try {
      const r = await app.api.op("database_exports", { site: site.value, path: folder.input.value.trim() });
      if (mine !== asked) return; // another site or folder was chosen meanwhile
      const plan = r.plan;
      listed = plan;
      const { notes, stop } = planNotes(plan);
      fill(found, exportsTable(plan), notes, h("p.field-help", plan.holds));
      topupRow.hidden = !r.api;
      topupLabel.textContent = " " + t("Then add the tags and details of posts uploaded since {date}, through {site}'s API",
        { date: plan.date, site: plan.title });
      const optional = plan.files.filter((f) => f.table !== "posts" && f.table !== "tags");
      options.hidden = !optional.length;
      fill(tables, optional.map((f) => h("label.check",
        h("input", { type: "checkbox", checked: true, value: f.table }), ` ${tableName(f.table)}`,
        h("span.muted", f.size === null ? "" : ` (${bytes(f.size)})`))));
      go.disabled = stop;
    } catch (err) {
      if (mine === asked) fill(found, h("p.error", err.message));
    }
  };
  site.addEventListener("change", ask);
  folder.input.addEventListener("change", ask);
  let dialog = null;
  const form = h("form.stack", { onsubmit: async (event) => {
    event.preventDefault();
    if (!listed) return;
    const boxes = [...tables.querySelectorAll("input")];
    try {
      const job = await app.api.op("database_download", { site: site.value, path: folder.input.value.trim(),
        name: preset.name ? "" : name.value.trim(), topup: !topupRow.hidden && topup.checked,
        // Every table unless one was unticked: then the ticked ones, by name.
        tables: boxes.every((box) => box.checked) ? null : boxes.filter((box) => box.checked).map((box) => box.value) });
      dialog.close();
      app.toast(t("Downloading the export files. Progress shows on the database's card and in Jobs."), "ok");
      if (job.folder) showWhenOpen(app, job.folder).catch(() => {});
    } catch (err) { app.toast(err.message, "error"); }
  } },
  h("div.field", h("label.field-label", t("Site")), site),
  folder.element,
  h("div.field", h("label.field-label", t("Name")), name),
  found, topupRow, options,
  h("div.button-row", go));
  dialog = openDialog({ title: t("Build a database from a site's exports"), size: "m", body: form });
  ask();
}

/** The choice whether an update deletes the older export files: it starts as the one
 * remembered (Settings > Storage), and is remembered itself when asked to be. */
export function olderFilesChoice(app) {
  const kept = !!app.settings.remove_older_exports;
  const older = h("input", { type: "checkbox", checked: kept });
  const remember = h("input", { type: "checkbox" });
  return {
    kept,
    element: h("div.stack",
      h("label.check", older, " ", t("Delete the older export files once the new ones are checked")),
      h("label.check", { "data-tip": t("Every update starts with this choice from now on, whichever the database. " +
        "Settings > Storage changes it too.") }, remember, " ", t("Remember this choice"))),
    chosen: () => older.checked,
    /** An update that leaves the export files as they are has nothing to choose. */
    off(yes) { older.disabled = remember.disabled = yes; },
    keep: () => (remember.checked && older.checked !== kept
      ? app.saveSettings({ remove_older_exports: older.checked }) : Promise.resolve()),
  };
}

/** Bring a database up to date, using whatever its site offers. The site's list is asked once,
 * and the dialog says what would be done and what it takes before anything is. */
export async function updateDatabase(app, d) {
  const body = h("div.stack", { "aria-live": "polite" }, h("p.muted", t("Looking at what can be updated…")));
  const dialog = openDialog({ title: t("Update {name}", { name: d.name }), size: "m", body });
  let r;
  try { r = await app.api.op("database_exports", { db: d.name }); } catch (err) {
    fill(body, h("p.error", err.message));
    return;
  }
  const untouched = h("p.field-help", t("Only posts' tags and details are updated. Images and videos you saved are not touched, and none is downloaded."));
  if (!r.steps.length) { fill(body, h("p", r.why_not)); return; }
  const start = async (args, said) => {
    try {
      await app.api.op("database_update", { db: d.name, ...args });
      dialog.close();
      app.toast(said, "ok");
    } catch (err) { app.toast(err.message, "error"); }
  };
  const started = t("Updating. Progress shows on the database's card and in Jobs.");
  if (r.steps.includes("sync")) {
    fill(body, h("p", t("This database was fetched through {site}'s API. Updating runs the same search again, adds the tags and details of the newer posts it finds, and rebuilds the database.",
      { site: r.title })), untouched,
    h("div.button-row", h("button.button.primary", { type: "button", onclick: () => start({}, started) }, t("Update"))));
    return;
  }
  const plan = r.plan;
  const posts = r.steps.includes("posts");
  const yours = d.status?.exports?.posts?.date;
  if (!plan) { // no list: only newer posts, through the API
    fill(body, h("p", t("{site} lists no export files, so only the tags and details of posts newer than this database's " +
      "newest will be added, through its API.", { site: r.title })), untouched,
    h("div.button-row", h("button.button.primary", { type: "button", onclick: () => start({}, started) }, t("Update"))));
    return;
  }
  const { notes, stop } = planNotes(plan);
  const newer = plan.files.some((f) => !f.present);
  // Export files here that the database was not built from yet: a rebuild is due.
  const unbuilt = (d.status?.stale || []).length > 0;
  const only = h("input", { type: "checkbox" });
  const older = olderFilesChoice(app);
  const go = h("button.button.primary", { type: "button" }, t("Update"));
  const blocked = () => (newer && stop && !only.checked) || (!newer && !posts && !unbuilt);
  const redraw = () => { go.disabled = blocked(); older.off(only.checked); };
  only.addEventListener("change", redraw);
  go.addEventListener("click", () => {
    // Nothing is downloaded where nothing is newer: the choice isn't shown, and isn't sent.
    const files = newer && !only.checked;
    if (files) older.keep().catch(() => {}); // a setting not saved is said by the app
    start({ exports: !only.checked, remove_older: files && older.chosen() }, started);
  });
  fill(body,
    newer
      ? h("p", yours ? t("Your export files are dated {yours}; {site} now lists {theirs}.", { yours, site: plan.title, theirs: plan.date })
        : t("{site} now lists export files dated {theirs}.", { site: plan.title, theirs: plan.date }),
      " ", t("The export files you don't have yet will be downloaded, and what changed will be rebuilt. This takes minutes for a large site, " +
        "and the database stays closed until it is done."))
      : unbuilt
        ? h("p", t("Your export files are the ones {site} lists now ({date}), but the database was built from earlier ones. " +
          "No export files need downloading. What changed will be rebuilt: this takes minutes for a large site, and the database stays closed until it is done.",
        { site: plan.title, date: plan.date }))
        : h("p", t("Your export files are the ones {site} lists now ({date}): nothing to download or rebuild.", { site: plan.title, date: plan.date })),
    newer ? exportsTable(plan) : null,
    newer ? notes : null,
    posts ? h("p", newer ? t("Then the tags and details of posts uploaded since {date} will be added, through {site}'s API.", { date: plan.date, site: plan.title })
      : t("The tags and details of newer posts will be added, through {site}'s API.", { site: plan.title }))
      : !newer && !unbuilt ? h("p.muted", t("There is nothing to update.")) : null,
    untouched,
    newer && posts ? h("label.check", only, " ", t("Only add newer posts' tags and details: leave the export files as they are")) : null,
    newer ? more(t("More options"), older.kept, older.element) : null, // open where it deletes
    h("div.button-row", go));
  redraw();
}
