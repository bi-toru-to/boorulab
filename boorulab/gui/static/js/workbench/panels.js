// The Workbench's own panels: Filters, Inspector, Saved searches and Jobs. Each is a
// contributed panel (app.registerPanel), dockable like an extension's. A panel that
// fetches does so only while shown, only when the query changed, and through
// app.memo, so going back to something already seen is instant.

import { keyOf, rowOf } from "./rows.js";
import { h, clear, num, short, bytes, fill, format } from "../core/dom.js";
import { createWidget } from "../core/widgets.js";
import { heldKey } from "../core/keymap.js";
import { lazyPanel } from "../core/layout.js";
import { listTerm } from "./lists.js";
import { metaTerm } from "./query.js";

import { N_, currentLang, t, tn } from "../core/i18n.js";
/** A thin animated bar along the top of whatever is loading. */
export function loadingBar() {
  return h("div.loading-bar", { "aria-hidden": "true" });
}

export function setLoading(el, on) {
  el.classList.toggle("is-loading", !!on);
  el.setAttribute("aria-busy", on ? "true" : "false");
}

/** The left and right keys between a row's buttons: a tag, its + and its −. */
function rowKeys(event) {
  const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
  if (!step) return;
  const buttons = [...event.currentTarget.querySelectorAll("button")];
  const to = buttons[buttons.indexOf(event.target) + step];
  if (!to) return;
  event.preventDefault();
  to.focus();
}

/** A tag as a control: click requires it, Alt-click excludes it; right-click for more.
 * `onClick` replaces what a click does (the Tags screen opens the tag instead). The tag
 * is the row's one Tab stop, so a long list of tags is a stop a tag, not three: its +
 * and − are reached from it with the right and left keys. */
export function tagButton(app, name, category, extra = null, { onClick } = {}) {
  return h("span.tag-row", { dataset: { cat: category || "other", context: "tag", tag: name }, onkeydown: rowKeys },
    h("button.tag", {
      type: "button",
      "data-tip": onClick ? t("{tag}. Click to see it in full, or add it to the search with + and −.", { tag: name })
        : t("{tag}. Click to require it or {alt}-click to exclude it. Right-click for more.", { tag: name, alt: heldKey("Alt") }),
      onclick: (event) => (onClick ? onClick(name, event) : app.qc.addTerm(event.altKey ? `-${name}` : name)),
    }, h("span.cat-dot"), name),
    extra,
    h("span.tag-actions",
      h("button.mini", { type: "button", tabindex: -1, "aria-label": t("Require {tag}", { tag: name }), "data-tip": t("Require"),
        onclick: () => app.qc.addTerm(name) }, "+"),
      h("button.mini", { type: "button", tabindex: -1, "aria-label": t("Exclude {tag}", { tag: name }), "data-tip": t("Exclude"),
        onclick: () => app.qc.addTerm(`-${name}`) }, "−")));
}

/** A pool as a control, as a tag is: click searches its posts, Alt-click leaves them out;
 * the last button searches the pool alone, in page order. By id, which needs no quoting. */
function poolButton(app, pool) {
  const name = pool.name || t("Pool {id}", { id: pool.id });
  const term = metaTerm("pool", String(pool.id));
  return h("span.tag-row", { dataset: { cat: "pool" } },
    h("button.tag", { type: "button", "data-tip": t("{pool} ({term}). Click to search its posts, {alt}-click to " +
      "leave them out.", { pool: name, term, alt: heldKey("Alt") }), onclick: (event) => app.qc.addTerm(event.altKey ? `-${term}` : term) },
    h("span.cat-dot"), name.replace(/_/g, " ")),
    h("span.tag-actions",
      h("button.mini", { type: "button", "aria-label": t("Search the posts of {pool}", { pool: name }), "data-tip": t("Add to the search"),
        onclick: () => app.qc.addTerm(term) }, "+"),
      h("button.mini", { type: "button", "aria-label": t("Leave out the posts of {pool}", { pool: name }), "data-tip": t("Leave out"),
        onclick: () => app.qc.addTerm(`-${term}`) }, "−"),
      h("button.mini", { type: "button", "aria-label": t("Read {pool} in page order", { pool: name }),
        "data-tip": t("Search only this pool, in page order"), onclick: () =>
          app.qc.setText(`${term} order:pool`, { now: true }) }, "≡"))); // i18n: code
}

// ------------------------------------------------------------------------- Filters

export function filtersPanel(container, app) {
  const open = new Set(["tags", "rating", "score"]);
  const render = () => {
    const catalog = app.catalog;
    if (!catalog) return;
    const query = app.store.get("query") || {};
    const scroll = container.scrollTop;
    const focused = document.activeElement?.closest?.("[data-field]")?.dataset.field;
    clear(container);
    const box = h("div.filters-panel");
    for (const group of catalog.groups) {
      const fields = catalog.filters.filter((f) => f.group === group.key);
      if (!fields.length) continue;
      const set = fields.filter((f) => query[f.name] !== undefined).length;
      const details = h("details.group", { open: open.has(group.key) || set > 0 },
        // Read as "Tags, 1 filter": the badge alone reads as "Tags1".
        h("summary", group.label, set ? [h("span.badge", { "aria-hidden": "true" }, String(set)),
          h("span.visually-hidden", tn(", {n} filter", ", {n} filters", set))] : null));
      details.addEventListener("toggle", () => {
        if (details.open) open.add(group.key); else open.delete(group.key);
      });
      for (const f of fields) {
        details.append(h("div.field", { dataset: { field: f.name } },
          h("label.field-label", { "data-tip-key": `filter:${f.name}` }, f.label,
            f.unit ? h("span.unit", ` (${f.unit})`) : null),
          createWidget(app, f, query[f.name], (value) => app.qc.update({ [f.name]: value }))));
      }
      box.append(details);
    }
    container.append(box);
    container.scrollTop = scroll;
    if (focused) container.querySelector(`[data-field="${focused}"] input, [data-field="${focused}"] button`)?.focus(); // i18n: code
  };
  const off = app.store.on(["catalog", "query"], render);
  render();
  return { destroy: off };
}

// ----------------------------------------------------------------------- Inspector

/** `box` filled with `children`, the focus kept if it was inside: on the same tag's same
 *  button in the same list, else on that list's first tag. Pressing a tag's + redraws the
 *  Inspector; the focused button would go with the old list, and NVDA read out the new one. */
function refill(box, ...children) {
  const was = document.activeElement;
  if (!was || !box.contains(was)) { fill(box, ...children); return; }
  const row = was.closest(".tag-row");
  const list = row ? [...box.querySelectorAll(".tag-list")].indexOf(row.closest(".tag-list")) : -1;
  const button = row ? [...row.querySelectorAll("button")].indexOf(was) : -1;
  fill(box, ...children);
  const lists = box.querySelectorAll(".tag-list");
  const into = lists[Math.max(list, 0)];
  const same = row && into && [...into.querySelectorAll(".tag-row")].find((r) => r.dataset.tag === row.dataset.tag);
  const target = same ? same.querySelectorAll("button")[Math.max(button, 0)] : into?.querySelector("button.tag");
  if (target) { target.focus(); return; }
  box.tabIndex = -1;  // nothing to stand on: the box itself, so the focus isn't lost to the page
  box.focus();
}

export function inspectorPanel(container, app) {
  const bar = loadingBar();
  const selectionBox = h("div.inspector-selection");
  const postBox = h("div.inspector-post", { hidden: true });
  container.append(bar, selectionBox, postBox);
  let seq = 0;
  let postSeq = 0;
  // The one loading bar is the selection's and the post's: on while either is fetched.
  const busy = { selection: false, post: false };
  const loading = (what, on) => { busy[what] = on; setLoading(container, busy.selection || busy.post); };

  const loadSelection = async () => {
    const mine = ++seq;
    loading("selection", true);
    try {
      await app.qc.settled;
      if (mine !== seq) return;
      if (app.store.get("idle")) {
        refill(selectionBox, h("p.empty", t("Search, and the tags of what it finds appear here.")));
        return;
      }
      if (app.store.get("count") === 0 || app.store.get("error")) {
        refill(selectionBox, h("p.empty", t("Nothing is selected, so there are no tags to show.")));
        return;
      }
      const payload = { db: app.store.get("db"), query: app.store.get("query") };
      const [common, related] = await Promise.all([
        app.memo("tags", { ...payload, limit: 30 }, { channel: "inspector-tags" }),
        app.memo("related", { ...payload, limit: 20 }, { channel: "inspector-related" }),
      ]);
      if (mine !== seq) return;
      refill(selectionBox, selectionDetails(app, common, related));
    } catch (err) {
      if (mine === seq && err.status !== 409) refill(selectionBox, h("p.empty", err.message));
    } finally {
      if (mine === seq) loading("selection", false);
    }
  };
  const lazy = lazyPanel({ key: () => `${app.store.get("db")} ${app.store.get("revision")}`, load: loadSelection });

  // `which`: the database whose copy of a merged image to show; the row's own at first.
  const showPost = async (_state, which = null) => {
    const id = app.store.get("selected");
    const mine = ++postSeq;
    if (id == null) {
      // Back to the selection: what it showed is still here; nothing is fetched. A
      // post still on its way is no longer waited for, so its bar goes too.
      postBox.hidden = true;
      selectionBox.hidden = false;
      loading("post", false);
      return;
    }
    selectionBox.hidden = true;
    postBox.hidden = false;
    const row = rowOf(app.store.get("posts"), id);
    // `id` is the row's key; the post is asked for by its own id on its own site.
    const copy = row?.on?.find((o) => o.db === which) || { db: row?.db || app.store.get("db"), id: row?.id ?? id };
    const choose = (db) => showPost(null, db);
    if (row && !which) fill(postBox, postDetails(app, { ...row, tags: [], pools: [], source: [] }, row, copy, choose));
    loading("post", true);
    try {
      const post = await app.memo("post", { db: copy.db, id: copy.id }, { channel: "inspector-post", urgent: true });
      if (mine !== postSeq) return;
      fill(postBox, postDetails(app, post, row, copy, choose));
    } catch (err) {
      if (mine === postSeq && err.status !== 409) fill(postBox, h("p.empty", err.message));
    } finally {
      if (mine === postSeq) loading("post", false);
    }
  };

  const offs = [app.store.on("revision", () => lazy.refresh()), app.store.on("selected", showPost)];
  return { show: lazy.show, hide: lazy.hide, destroy() { offs.forEach((off) => off()); } };
}

function selectionDetails(app, common, related) {
  const sampled = common.sampled < common.posts;
  return h("div.inspector",
    h("h3.section-title", { "data-tip": sampled ? t("The commonest tags in what the search selects. Counted on " +
      "{sampled} of the {posts} posts; ≈ marks an estimate.", { sampled: num(common.sampled), posts: num(common.posts) })
      : t("The commonest tags in what the search selects.") },
    t("Common tags")),
    h("div.tag-list", common.tags.map((tag) => tagButton(app, tag.name, tag.category,
      h("span.tag-count", { "data-tip": t("{share} of these posts", { share: percent(tag.share, 1) }) },
        `${sampled ? "≈" : ""}${short(tag.estimate)}`)))),
    h("h3.section-title", { "data-tip": t("Tags far commoner here than across the whole site: " +
      "what typically goes with this selection.") }, t("Goes with it")),
    related.tags.length
      ? h("div.tag-list", related.tags.map((tag) => tagButton(app, tag.name, tag.category,
        h("span.tag-count", { "data-tip": t("{share} of these posts, {site} of the site", {
          share: percent(tag.share, 0), site: percent(tag.site_share, 2) }) }, `×${tag.lift.toFixed(1)}`))))
      : h("p.muted", t("Nothing stands out yet.")));
}

export function postFacts(post) {
  return [
    [t("Rating"), post.rating], [t("Score"), num(post.score)], [t("Favourites"), num(post.fav_count)],
    [t("Type"), `${post.media || ""} ${post.ext || ""}`.trim()],
    [t("Pixels"), post.width ? `${post.width} × ${post.height}` : "–"],
    [t("Size"), bytes(post.file_size)],
    [t("Uploaded"), `${(post.created_at || "").slice(0, 10)}${post.created_at_estimated ? " (estimated)" : ""}`],
  ];
}

export function postTags(app, post) {
  return [
    post.pools?.length ? h("div", h("h3.section-title", t("Pools")),
      h("div.tag-list", post.pools.map((p) => poolButton(app, p)))) : null,
    (post.tags || []).map((group) => h("div.tag-group",
      h("h3.section-title", { dataset: { cat: group.category } }, group.category),
      h("div.tag-list", group.tags.map((tag) => tagButton(app, tag, group.category))))),
    post.source?.length ? h("div", h("h3.section-title", t("Sources")),
      h("ul.plain.sources", post.source.map((s) => h("li", /^https?:\/\//.test(s)
        ? h("a", { href: s, target: "_blank", rel: "noopener noreferrer" }, s) : s)))) : null,
  ];
}

/** A merged image's copies, one per database holding it: the home database first, then
 * the others in the order chosen. Each shows its own tags and details, and opens its page. */
function postCopies(app, row, copy, choose) {
  if (!(row?.on?.length > 1)) return null;
  const home = app.store.get("db");
  return h("div.post-copies",
    h("div.segmented", { role: "radiogroup", "aria-label": t("This image on each database") },
      row.on.map((o) => h("span.post-copy",
        h("button.segment", { type: "button", role: "radio", "aria-checked": String(o.db === copy.db),
          "data-tip": t("{db}'s post {id}: its tags, score and details there.", { db: o.db, id: o.id }), onclick: () => choose(o.db) }, o.db),
        o.page ? h("a.post-copy-link", { href: o.page, target: "_blank", rel: "noopener noreferrer",
          "aria-label": t("Open post {id} on {db}'s site", { id: o.id, db: o.db }),
          "data-tip": t("Open post {id} on its site", { id: o.id }) }, "↗") : null))),
    copy.db !== home ? h("p.field-help", t("Tags as {db} names them. The search is written for {home}, " +
      "so a tag added from here is looked up there.", { db: copy.db, home })) : null);
}

function postDetails(app, post, row = null, copy = null, choose = null) {
  const referrer = (row?.on?.find((o) => o.db === copy?.db)?.referrer ?? row?.referrer ?? app.store.get("referrer")) || "no-referrer";
  return h("div.inspector",
    postCopies(app, row, copy, choose),
    h("div.post-head",
      post.thumbnail ? h("button.post-thumb-button", { type: "button", "aria-label": t("Enlarge post id {id}", { id: post.id }),
        "data-tip": t("Enlarge"), onclick: () => app.emit("enlarge", row ? keyOf(row) : post.id) },
      h("img.post-thumb", { src: post.thumbnail, alt: "", referrerpolicy: referrer })) : null,
      h("div",
        h("p.post-id", t("Post id {id}", { id: post.id })),
        h("p", h("a", { href: post.page, target: "_blank", rel: "noopener noreferrer" }, t("Open on the site"))),
        h("button.link-button", { type: "button", onclick: () => app.store.set({ selected: null }) },
          t("Back to the selection")))),
    h("dl.facts", postFacts(post).flatMap(([k, v]) => [h("dt", k), h("dd", v)])),
    postTags(app, post));
}

// --------------------------------------------------------------------------- Saved

export function savedPanel(container, app) {
  const render = () => {
    const searches = app.store.get("savedSearches") || [];
    clear(container);
    if (!searches.length) {
      container.append(h("p.empty", t("No saved searches yet. Use ☆ beside the search to keep one.")));
      return;
    }
    container.append(h("ul.saved-list", searches.map((s) => h("li.saved", { dataset: { context: "saved", name: s.name } },
      h("button.saved-open", { type: "button", "data-tip": s.text || JSON.stringify(s.query),
        onclick: () => openSaved(app, s) }, s.name),
      h("button.mini", { type: "button", "aria-label": t("Delete {name}", { name: s.name }),
        "data-tip": t("Delete this saved search"), onclick: () => deleteSaved(app, s) }, "×")))));
  };
  const off = app.store.on("savedSearches", render);
  render();
  return { destroy: off };
}

export function openSaved(app, saved) {
  return saved.text ? app.qc.setText(saved.text, { now: true }) : app.qc.setQuery(saved.query);
}

/** Forget a saved search, with Undo in the toast that says so: one click must not lose it. */
export async function deleteSaved(app, saved) {
  const db = app.store.get("db");
  try {
    await app.api.op("search_delete", { db, name: saved.name });
    app.emit("searches-changed");
    app.toast(t("Deleted “{name}”.", { name: saved.name }), "ok", { label: t("Undo"), undoes: true, run: async () => {
      await app.api.op("search_save", { db, name: saved.name, query: saved.query, text: saved.text || "" });
      app.emit("searches-changed");
    } });
  } catch (err) { app.toast(err.message, "error"); }
}

// ---------------------------------------------------------------------------- Jobs

export async function resumeJob(app, id) {
  try {
    await app.api.op("job_resume", { id });
    app.toast(t("Started again: it carries on where it stopped."), "ok");
  } catch (err) { app.toast(err.message, "error"); }
}

export async function openJobFolder(app, id) {
  try { await app.api.op("reveal", { job: id }); } catch (err) { app.toast(err.message, "error"); }
}

/** "14:02" today, "17 Oct, 14:02" another day. */
export function when(seconds) {
  if (!seconds) return "";
  const date = new Date(seconds * 1000);
  return date.toDateString() === new Date().toDateString() ? format("time").format(date) : format("datetime").format(date);
}

const ENDED = { done: N_("Finished"), cancelled: N_("Stopped"), failed: N_("Failed") };
/** What a job's stages are doing, in words. */
const STEPS = { select: N_("choosing the posts"), download: N_("saving files"), tag_files: N_("writing tag files"),
  resize: N_("resizing images"),
  "fetch posts' tags and details": N_("fetching posts' tags and details"), // i18n: code
  "download the export files": N_("downloading the export files") }; // i18n: code

/** The unit a job counts bytes in, as the server names it. */
const BYTES = N_("bytes");

/** The newest run of each job: a resumed or repeated job replaces its earlier run. */
export function latestRuns(jobs) {
  const seen = new Map();
  for (const job of [...jobs].sort((a, b) => b.id - a.id)) {
    const key = job.key || `id:${job.id}`;
    if (!seen.has(key)) seen.set(key, { ...job, runs: 0 });
    seen.get(key).runs += 1;
  }
  return [...seen.values()];
}

/** Seconds left in words: "40 s left", "3 min left", "2.5 h left". */
export function timeLeft(seconds) {
  if (seconds == null) return "";
  if (seconds < 90) return t("{n} s left", { n: Math.max(1, Math.round(seconds)) });
  if (seconds < 90 * 60) return t("{n} min left", { n: Math.round(seconds / 60) });
  return t("{n} h left", { n: format("decimal").format(Math.round(seconds / 360) / 10) });
}

/** A share as a percentage, in the language's way: 0.123 -> "12.3%". */
function percent(share, digits) {
  return new Intl.NumberFormat(currentLang(), { style: "percent", maximumFractionDigits: digits,
    minimumFractionDigits: digits }).format(share);
}

/** One job as a list item: what it is doing, its progress, and Stop / Resume. */
export function jobItem(app, job) {
  const progress = job.progress;
  // A run's share of the whole, where the server knows it; else the step's own.
  const share = progress?.fraction ?? (progress?.total ? progress.done / progress.total : null);
  const running = job.state === "running" || job.state === "queued";
  const ended = ENDED[job.state] && t(ENDED[job.state]);
  // Bytes read as sizes ("127 MB of 2 GB"): a count of them is ten digits for a site's exports.
  const sized = progress && [BYTES, t(BYTES)].includes(progress.unit);
  const amount = sized ? bytes : num;
  const unit = sized ? "" : progress?.unit || "";
  const counted = !progress ? "" : (progress.total
    ? t("{done} of {total} {unit}", { done: amount(progress.done), total: amount(progress.total), unit })
    : t("{done} {unit}", { done: amount(progress.done), unit })).trim();
  // A step this list has words for reads "while saving files"; any other is named as the job names it.
  const known = STEPS[progress?.stage];
  const step = (known && t(known)) || progress?.stage || "";
  const where = progress?.batch ? ` (${progress.batch})` : "";
  let detail = "";
  if (job.error) detail = job.error.message;
  else if (running && progress) {
    const whole = progress.overall && share !== null
      ? ` · ${progress.eta != null ? t("{share} of the whole, {left}", { share: percent(share, 0), left: timeLeft(progress.eta) })
        : t("{share} of the whole", { share: percent(share, 0) })}` : "";
    detail = `${step[0]?.toUpperCase() ?? ""}${step.slice(1)}${where}: ${counted}${whole}`;
  }
  else if (job.state === "cancelled") {
    if (!progress) detail = t("Stopped before it began.");
    else if (counted && progress.total) {
      detail = known
        ? t("Stopped while {step}{batch}, at {counted}. Resume carries on from there.", { step, batch: where, counted })
        : t("Stopped during the step “{step}”{batch}, at {counted}. Resume carries on from there.", { step, batch: where, counted });
    } else {
      detail = known ? t("Stopped while {step}{batch}. Resume carries on from there.", { step, batch: where })
        : t("Stopped during the step “{step}”{batch}. Resume carries on from there.", { step, batch: where });
    }
  } else if (job.state === "done") detail = t("Finished.");
  return h("li.job", { dataset: { state: job.state, context: "job", id: String(job.id) }, tabindex: 0 },
    h("div.job-head", h("span.job-title", job.title,
      job.run > 1 ? h("span.job-run", { "data-tip": t("This job has been started {n} times, and each run carries on " +
        "from the last.", { n: job.run }) }, ` ${t("run {n}", { n: job.run })}`) : null),
    h("span.job-state", ended ? t("{state} {when}", { state: ended, when: when(job.finished) })
      : running ? t("started {when}", { when: when(job.started) }) : job.state)),
    h("div.progress", { role: "progressbar", "aria-label": job.title,
      "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": share === null ? undefined : Math.round(share * 100) },
    h("span.progress-fill", { class: share === null && running ? "indeterminate" : undefined,
      style: { width: share === null ? (running ? "100%" : job.state === "done" ? "100%" : "0%") : `${(share * 100).toFixed(1)}%` } })),
    h("p.job-detail", detail),
    h("div.button-row.start",
      running ? h("button.button", { type: "button",
        "data-tip": t("Stop at the next safe point. What is saved stays, and Resume carries on."),
        onclick: () => app.api.op("job_cancel", { id: job.id }) }, t("Stop")) : null,
      !running && job.can_rerun ? h("button.button", { type: "button",
        "data-tip": t("Start it again. Files already saved are skipped and partial ones resumed."),
        onclick: () => resumeJob(app, job.id) }, job.state === "done" ? t("Run again") : t("Resume")) : null,
      job.folder ? h("button.button", { type: "button", "data-tip": job.folder,
        onclick: () => openJobFolder(app, job.id) }, t("Open the folder")) : null));
}

export function jobsPanel(container, app) {
  const render = () => {
    const jobs = latestRuns(app.store.get("jobs") || []);
    clear(container);
    if (!jobs.length) {
      container.append(h("p.empty", t("Saves and runs appear here while they work, with a way to stop them.")));
      return;
    }
    container.append(h("ul.jobs", jobs.map((job) => jobItem(app, job))));
  };
  const off = app.store.on("jobs", render);
  render();
  return { destroy: off };
}

// --------------------------------------------------------------------------- Lists

export function listsPanel(container, app) {
  const render = () => {
    const lists = app.store.get("lists") || [];
    clear(container);
    if (!lists.length) {
      container.append(h("p.empty", t("No post lists yet. Pick posts, right-click and choose “Add to a list…”, " +
        "or link a file of ids or md5s you already have.")));
    } else {
      container.append(h("ul.saved-list", lists.map((l) => h("li.saved",
        { dataset: { context: "list", name: l.name } },
        h("button.saved-open", { type: "button",
          "data-tip": l.problem ? t("{problem}. Click to search only these. Right-click for more.", { problem: l.problem })
            : t("{count} posts, in {path}. Click to search only these. Right-click for more.",
              { count: num(l.count), path: l.path }),
          onclick: () => app.qc.addTerm(listTerm(l.name)) },
        l.name, h("span.tag-count", ` ${num(l.count)}`), l.linked ? h("span.muted", " (linked)") : null),
        h("button.mini", { type: "button", "aria-label": t("Leave out the posts in {list}", { list: l.name }),
          "data-tip": t("Leave these posts out of the search"), onclick: () => app.qc.addTerm(listTerm(l.name, true)) }, "−")))));
    }
    container.append(h("div.button-row.start", h("button.link-button", { type: "button",
      "data-tip": t("Name a text file of post ids or md5s, one per line, kept anywhere. It is read in place, " +
        "so editing it changes the next search."), onclick: () => app.emit("list-link") }, t("Link a file…")),
    h("button.link-button", { type: "button", "data-tip": t("A list of the posts the files in a folder are, by " +
      "their md5s: search them, or leave out what you already have."), onclick: () => app.emit("list-from-files") },
    t("Files on disk…"))));
  };
  const off = app.store.on("lists", render);
  render();
  return { destroy: off };
}
