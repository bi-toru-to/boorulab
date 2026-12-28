// The result views -- a thumbnail grid, a table, statistics -- each a contributed view
// (app.registerView). Before the first search the results show
// where to start instead of the whole catalogue.

import { h, clear, num, short, bytes, fill } from "../core/dom.js";
import { loadingBar, setLoading, openSaved } from "./panels.js";
import { siteBadges, sitesLine } from "./sites.js";
import { countedApart, searchNotes } from "./funnel.js";
import { labelStrip, labelStyle, tileAttributes } from "./tile_labels.js";
import { asKey, keyOf, referrerOf } from "./rows.js";
import { postKeys } from "./post_keys.js";

import { partSized } from "./plan_size.js";
import { t, tn } from "../core/i18n.js";
/**
 * A click on a post, as in a file browser: a plain click picks it alone (and shows it
 * in the inspector; again, lets go), Ctrl-click adds or removes it, Shift-click picks
 * the run from the last one clicked. The right-click menu then acts on all picked.
 */
export function pickPost(app, id, event = {}) {
  // By key (rows.js): the id, or site and id where several sites' posts share ids.
  const ids = (app.store.get("posts") || []).map(keyOf);
  let picked = new Set(app.store.get("picked") || []);
  const anchor = app.store.get("pickAnchor") ?? id;
  const ctrl = event.ctrlKey || event.metaKey;
  if (event.shiftKey && ids.includes(anchor)) {
    const [a, b] = [ids.indexOf(anchor), ids.indexOf(id)].sort((x, y) => x - y);
    if (!ctrl) picked = new Set();
    ids.slice(a, b + 1).forEach((x) => picked.add(x));
    app.store.set({ picked, selected: id });
  } else if (ctrl) {
    if (picked.has(id)) picked.delete(id); else picked.add(id);
    app.store.set({ picked, pickAnchor: id, selected: picked.has(id) ? id : app.store.get("selected") });
  } else {
    const again = app.store.get("selected") === id && picked.size <= 1;
    app.store.set({ picked: again ? new Set() : new Set([id]), pickAnchor: id, selected: again ? null : id });
  }
}

/** A right-click on a post that is not picked picks it alone first, as a file browser
 * does; on a picked one, the menu acts on everything picked. */
function rightClickPicks(app, id) {
  const picked = app.store.get("picked") || new Set();
  if (!picked.has(id)) app.store.set({ picked: new Set([id]), pickAnchor: id });
}

const MARKS = ["selected", "picked", "pickAnchor"];

function startScreen(app) {
  const box = h("div.start-page");
  box.append(h("h2.start-title", t("Search the catalogue")),
    h("p.muted", t("Type tags and metatags above, such as forest -night score:>=50 order:score, or pick a saved search.")),
    h("div.button-row.start-actions",
      h("button.button", { type: "button", onclick: () => app.emit("focus-search") }, t("Type a search")),
      h("button.button", { type: "button", "data-tip": t("Run an empty search: every post, unsorted."),
        onclick: () => app.qc.setText("", { now: true }) }, t("Show everything"))));
  const searches = app.store.get("savedSearches") || [];
  if (searches.length) {
    box.append(h("h3.section-title", t("Saved searches")),
      h("ul.plain.start-saved", searches.map((s) => h("li",
        h("button.link-button", { type: "button", "data-tip": s.text, onclick: () => openSaved(app, s) }, s.name)))));
  }
  return box;
}

function emptyState(app) {
  if (app.store.get("idle")) return startScreen(app);
  const error = app.store.get("error");
  if (error) {
    const field = error.fieldPath?.[0];
    return h("div.empty", { role: "alert" }, h("p", error.message),
      field ? h("p.muted", t("It concerns {field}.", { field: String(field).replace(/_/g, " ") })) : null);
  }
  if (app.store.get("counting") || app.store.get("loading")) return null;
  if (app.store.get("count") === 0) {
    // A note may say why: a rare tag that reads as a slip for one used far more.
    const notes = app.store.get("siteCounts") ? null : searchNotes(app.store.get("diagnostics"));
    return h("div.empty", h("p", t("Nothing matches all of these terms.")), notes,
      h("p.muted", t("The Funnel panel shows which filter removed the most. Remove a chip to widen the search.")));
  }
  return null;
}

function sentinel(app) {
  const el = h("div.sentinel", { "aria-hidden": "true" });
  const observer = new IntersectionObserver((entries) => {
    if (entries.some((e) => e.isIntersecting)) app.qc.loadMore();
  }, { rootMargin: "600px" });
  observer.observe(el);
  return { el, observer };
}

/** Shared by the grid and the table: the loading bar and the empty or start state. */
function resultsFrame(container, app) {
  const bar = loadingBar();
  const empty = h("div.empty-slot");
  container.append(bar, empty);
  const draw = (state) => {
    setLoading(container, state.counting || state.loading);
    clear(empty);
    if (!(state.posts || []).length) {
      const content = emptyState(app);
      if (content) empty.append(content);
    }
  };
  return { draw, keys: ["posts", "error", "counting", "loading", "count", "idle"] };
}

export function gridView(container, app) {
  const frame = resultsFrame(container, app);
  const grid = h("div.grid", { role: "list", "aria-label": t("Posts") });
  const more = sentinel(app);
  container.append(grid, more.el);
  let shown = 0;
  let first = null;
  // One Tab stop for all the tiles; the arrow keys move between them (post_keys.js).
  const keys = postKeys(grid, { item: "button.tile-open", keyOf: (el) => asKey(el.parentNode.dataset.key),
    current: () => grid.querySelector(".tile.is-current > .tile-open"), // i18n: code
    more: () => app.qc.loadMore(),
    enlarge: (key) => app.emit("enlarge", key), pick: (key, event) => pickPost(app, key, event) });

  const tile = (post, referrer) => {
    const key = keyOf(post);
    const button = h("button.tile-open", {
      type: "button", tabindex: -1, "aria-label": t("Post id {id}, {rating}, score {score}", { id: post.id, rating: post.rating, score: post.score }),
      "aria-pressed": String((app.store.get("picked") || new Set()).has(key)),
      "data-empty": t("No preview"), // shown by the stylesheet when there is no thumbnail
      onclick: (event) => pickPost(app, key, event),
      ondblclick: () => app.emit("enlarge", key),
    });
    if (post.thumbnail) {
      const img = h("img", { src: post.thumbnail, alt: "", loading: "lazy", decoding: "async",
        referrerpolicy: referrerOf(post, referrer), draggable: "false" });
      img.addEventListener("load", () => button.classList.add("loaded"));
      img.addEventListener("error", () => { img.remove(); button.classList.add("no-thumb"); });
      button.append(img);
    } else {
      button.classList.add("no-thumb");
    }
    // `id` stays the post's own for a right-click entry of an extension; `key` is what
    // the app finds the row by.
    return h("div.tile", { role: "listitem", dataset: { id: post.id, key, media: post.media || "", context: "post" },
      oncontextmenu: () => rightClickPicks(app, key) },
      button,
      labelStrip(app, post),
      siteBadges(post),
      h("button.tile-enlarge", { type: "button", "aria-label": t("Enlarge post id {id}", { id: post.id }), "data-tip": t("Enlarge"),
        tabindex: -1, onclick: () => app.emit("enlarge", key) }, "⤢"));
  };

  const mark = (state) => {
    const picked = state.picked || new Set();
    grid.querySelectorAll(".tile").forEach((tile) => {
      const id = asKey(tile.dataset.key);
      tile.firstChild.setAttribute("aria-pressed", String(picked.has(id)));
      tile.classList.toggle("is-current", id === state.selected);
    });
    keys.refresh();
  };
  const render = (state, changed = ["posts"]) => {
    if (changed.every((key) => MARKS.includes(key))) { mark(state); return; }
    const posts = state.posts || [];
    // A page loaded afresh -- not one more appended -- is drawn afresh, even at the same length.
    if (posts.length < shown || shown === 0 || posts[0] !== first) { clear(grid); shown = 0; keys.reset(); }
    first = posts[0];
    for (const post of posts.slice(shown)) grid.append(tile(post, state.referrer));
    shown = posts.length;
    mark(state);
    frame.draw(state);
  };
  const off = app.store.on([...frame.keys, ...MARKS], render);
  render(app.store.state);

  // Which labels the tiles show, and whether with icons and colours, follow the
  // settings; a label an extension adds later shows once it is registered.
  let chosen = "";
  let asked = JSON.stringify(tileAttributes(app));
  const relabel = () => {
    labelStyle(grid, app.settings);
    const now = JSON.stringify(app.settings.tile_labels ?? null);
    if (now === chosen) return;
    chosen = now;
    // A label reading what the posts were not fetched with: fetch them again.
    const attrs = JSON.stringify(tileAttributes(app));
    if (attrs !== asked) {
      asked = attrs;
      if ((app.store.get("posts") || []).length) app.qc.loadPage(0);
    }
    const posts = new Map((app.store.get("posts") || []).map((p) => [String(keyOf(p)), p]));
    grid.querySelectorAll(".tile").forEach((tile) => {
      const post = posts.get(tile.dataset.key);
      if (post) tile.querySelector(".tile-meta")?.replaceWith(labelStrip(app, post));
    });
  };
  relabel();
  const offSettings = app.store.on("settings", relabel);
  const offLabels = app.on("contribution", ({ kind }) => { if (kind === "tileLabels") { chosen = ""; relabel(); } });
  return { destroy() { off(); offSettings(); offLabels(); more.observer.disconnect(); } };
}

export function tableView(container, app) {
  const frame = resultsFrame(container, app);
  const body = h("tbody");
  const table = h("table.table", h("caption.visually-hidden", t("Posts")),
    h("thead", h("tr", [t("Post id"), t("Rating"), t("Score"), t("Favourites"), t("Type"), t("Size"), t("Pixels"), t("Uploaded")]
      .map((label) => h("th", { scope: "col" }, label)))), body);
  const more = sentinel(app);
  container.append(h("div.table-wrap", table), more.el);
  let first = null;
  // One Tab stop for all the rows; the up and down keys move between them.
  const keys = postKeys(body, { item: "tr", keyOf: (el) => asKey(el.dataset.key),
    current: () => body.querySelector("tr.is-current"), more: () => app.qc.loadMore(),
    enlarge: (key) => app.emit("enlarge", key), pick: (key, event) => pickPost(app, key, event) });
  const render = (state) => {
    // The rows are drawn afresh: the one that had the focus gets it back.
    const focused = body.contains(document.activeElement);
    clear(body);
    if ((state.posts || [])[0] !== first) keys.reset(); // other results, not more of these
    first = (state.posts || [])[0];
    const picked = state.picked || new Set();
    for (const p of state.posts || []) {
      body.append(h("tr", {
        tabindex: -1, "aria-selected": String(picked.has(keyOf(p))), dataset: { context: "post", id: p.id, key: keyOf(p) },
        class: keyOf(p) === state.selected ? "is-current" : undefined,
        onclick: (e) => pickPost(app, keyOf(p), e), ondblclick: () => app.emit("enlarge", keyOf(p)),
        oncontextmenu: () => rightClickPicks(app, keyOf(p)),
      },
      h("td", String(p.id)), h("td", p.rating), h("td.num", num(p.score)), h("td.num", num(p.fav_count)),
      h("td", p.ext), h("td.num", bytes(p.file_size)),
      h("td.num", p.width ? `${p.width}×${p.height}` : "–"),
      h("td", (p.created_at || "").slice(0, 10))));
    }
    keys.refresh({ focus: focused });
    frame.draw(state);
  };
  const off = app.store.on([...frame.keys, ...MARKS], render);
  render(app.store.state);
  return { destroy() { off(); more.observer.disconnect(); } };
}

function bars(title, rows, help) {
  const max = Math.max(1, ...rows.map((r) => r.count));
  return h("figure.stat", h("figcaption", { "data-tip": help }, title),
    h("ul.bars", rows.map((r) => h("li.bar-row", { "data-tip": `${r.name}: ${num(r.count)}` },
      h("span.bar-name", String(r.name ?? "none")),
      h("span.bar", h("span.bar-fill", { style: { width: `${(100 * r.count / max).toFixed(1)}%` } })),
      h("span.bar-count", short(r.count))))));
}

export function statsView(container, app) {
  const box = h("div.stats");
  container.append(loadingBar(), box);
  let seq = 0;
  const load = async () => {
    const mine = ++seq;
    if (app.store.get("idle")) { fill(box, startScreen(app)); return; }
    setLoading(container, true);
    try {
      await app.qc.settled;
      if (mine !== seq) return;
      // Several sites: the merged results, as the count counts them.
      const multi = app.qc.multi;
      const asked = { db: app.store.get("db"), query: app.store.get("query"), ...app.qc.sitesArgs };
      const s = await app.memo(multi ? "multi_stats" : "stats", asked, { channel: "stats" });
      if (mine !== seq) return;
      fill(box,
        h("p.stat-lede", s.unsized ? partSized(s) : multi
          ? tn("{n} post, {size} as the sites store it.", "{n} posts, {size} as the sites store them.", s.posts, { size: bytes(s.bytes) })
          : tn("{n} post, {size} as the site stores it.", "{n} posts, {size} as the site stores them.", s.posts, { size: bytes(s.bytes) })),
        multi && s.apart ? h("p.muted", countedApart()) : null,
        multi ? sitesLine(s.sites) : null,
        h("div.stat-grid",
          bars(t("Ratings"), s.ratings, t("Posts by content rating.")),
          bars(t("Media"), s.media, t("Posts by kind of file.")),
          bars(t("File types"), s.ext, t("Posts by file extension.")),
          s.score ? bars(t("Score"), s.score, t("Posts by score band. The bands widen as scores rise.")) : null,
          s.years ? bars(t("Uploaded"), s.years, t("Posts by upload year.")) : null));
    } catch (err) {
      if (mine === seq && err.status !== 409) fill(box, h("p.empty", err.message));
    } finally {
      if (mine === seq) setLoading(container, false);
    }
  };
  const off = app.store.on("revision", load);
  load();
  return { destroy() { off(); } };
}
