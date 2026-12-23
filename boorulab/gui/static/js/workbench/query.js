// The Workbench's query: one value, three views -- the search text, the chips and
// the query object -- kept in step through the server's parse and format, so the
// booru syntax has a single implementation (boorulab/syntax.py).
//
// Only a change in the query's meaning reloads anything: typing waits for the search
// delay (a setting; Enter searches at once), and text that comes back to the query
// already shown does nothing at all.
//
// State in app.store:
//   text, query, terms, problems      what is being asked
//   count, total, counting, error      the live answer
//   posts, offset, hasMore, loading    the results being shown
//   selected                           the post the inspector shows, or null
//   revision                           bumps when a different query is run
//   idle                               nothing has been searched yet

import { idsOf, keyOf, rowOf } from "./rows.js";
import { debounce } from "../core/dom.js";
import { tileAttributes } from "./tile_labels.js";

import { t } from "../core/i18n.js";
/** Split search text into terms the way the server does: `key:"a b"` stays whole. */
/** Whether a several-site search's shaping steps and its best N count every site's
 * pictures together ("Shape them together"): yes, until it is unticked. */
export const shapesTogether = (store) => store.get("shapeAcross") !== false;

export function tokens(text) {
  return text.match(/-?~?[A-Za-z_][\w-]*:"(?:[^"\\]|\\.)*"|\S+/g) || [];
}

/** A `key:value` term, quoted when the value holds a space or a quote. */
export function metaTerm(key, value, { exclude = false } = {}) {
  const text = String(value);
  const safe = text && !/[\s"]/.test(text) ? text : `"${text.replace(/[\\"]/g, "\\$&")}"`;
  return `${exclude ? "-" : ""}${key}:${safe}`;
}

const HISTORY = 50;
/** The searches the box offers when empty, per database. */
const RECENT = 20;

/** ``text`` first among the recent searches, once; at most ``max`` kept. */
export function remember(list, text, max = RECENT) {
  const searched = (text || "").trim();
  if (!searched) return list;
  return [searched, ...list.filter((x) => x !== searched)].slice(0, max);
}

export class QueryController {
  constructor(app) {
    this.app = app;
    this.store = app.store;
    this.store.set({ text: "", query: {}, terms: [], problems: [], count: null, total: null,
      counting: false, error: null, posts: [], offset: 0, hasMore: false, loading: false,
      selected: null, revision: 0, referrer: "", idle: true });
    /** Resolves when the current query's count and first page are in: panels that
     * also scan wait for it, so the grid comes first. */
    this.settled = Promise.resolve();
    this._parseSeq = 0;
    this._refreshSeq = 0;
    this._pageSeq = 0;
    this._shown = null;
    this._timer = null;
    this._history = [];
    this._times = []; // when each of them was searched
    this._future = [];
    this._navigating = false;
    this._parse = debounce((text) => this._parseNow(text, false), 150);
    this._remember = debounce((text) => {
      const patch = {};
      if (this.app.settings.open_with === "last") patch.last_search = text;
      // The search box offers these when it is empty: the last ones, per database.
      const recent = this.app.settings.recent_searches || {};
      const mine = remember(recent[this.db || ""] || [], text);
      if (JSON.stringify(mine) !== JSON.stringify(recent[this.db || ""] || [])) {
        patch.recent_searches = { ...recent, [this.db || ""]: mine };
      }
      if (Object.keys(patch).length) this.app.saveSettings(patch).catch(() => {});
    }, 2000);
  }

  get db() { return this.store.get("db"); }
  /** Searching a site itself through its API (a "live:" source): no count, and pages
   * that continue from a cursor rather than an offset. */
  get live() { return (this.db || "").startsWith("live:"); }
  /** Several databases searched together ("Sites"): counts per database, merged pages. */
  get multi() { return !this.live && (this.store.get("alsoDbs") || []).length > 0; }
  get _multiArgs() {
    // The text too: each database reads it with its own search aliases.
    return { db: this.db, dbs: this.store.get("alsoDbs"), combine: this.store.get("combine") || "any",
      prefer: this.store.get("prefer") || "order", shape_across: shapesTogether(this.store),
      text: this.store.get("text") || null };
  }
  /** The other sites of a several-site search, as a save or a collection batch takes
   * them -- or nothing, for one site. */
  get sitesArgs() {
    if (!this.multi) return {};
    const { dbs, combine, prefer, shape_across, text } = this._multiArgs;
    return { dbs, combine, prefer, shape_across, text };
  }
  get query() { return this.store.get("query"); }

  // -- changing the query ------------------------------------------------------------

  /** The user typed: parse soon (the chips follow), search after the delay. With
   * `now`, search at once -- Enter, or a click that edits the text. */
  /** Read the search text again, for another database: its words can mean other
   * things there (e621's rating:safe is Danbooru's general), and its tags be unknown. */
  /** Search again after a setting that changes every search's results but not its
   * query -- "Always leave out" -- so no panel shows what it kept from before. */
  rereadAll() {
    this.app.forget();
    return this.reread();
  }

  reread() {
    const text = this.store.get("text") || "";
    if (!text.trim()) return this.refresh();
    this._shown = null;
    return this.setText(text, { now: true });
  }

  setText(text, { now = false } = {}) {
    this.store.set({ text });
    if (now) { this._parse.cancel(); return this._parseNow(text, true); }
    this._parse(text);
    return null;
  }

  async _parseNow(text, now) {
    const seq = ++this._parseSeq;
    const parsed = await this.app.api.op("parse", { db: this.db, text });
    if (seq !== this._parseSeq) return;
    this._accept(parsed, { keepText: true, delay: now ? 0 : (this.app.settings.search_delay ?? 900) });
  }

  /** Replace the whole query (a control changed it): write it as text, then search. */
  async setQuery(query) {
    if (query.sort_by === "random" && query.seed == null) {
      query = { ...query, seed: Math.floor(Math.random() * 1e9) };
    }
    const seq = ++this._parseSeq;
    let formatted;
    try {
      formatted = await this.app.api.op("format", { db: this.db, query });
    } catch (err) {
      // A value a filter cannot read: say so, rather than leave the search as it was.
      if (seq === this._parseSeq && err.status !== 409) this.app.toast(err.message, "error");
      return;
    }
    if (seq !== this._parseSeq) return;
    this._accept(formatted, { keepText: formatted.text === null, delay: 0 });
  }

  /** Merge into the query; a null value removes that field. */
  update(patch) {
    const next = { ...this.query };
    for (const [key, value] of Object.entries(patch)) {
      if (value === null || value === undefined || (Array.isArray(value) && !value.length)) {
        delete next[key];
      } else {
        next[key] = value;
      }
    }
    return this.setQuery(next);
  }

  /** Swap one term of the text for another (or remove it, with ""), then search. */
  replaceTerm(old, replacement) {
    const parts = tokens(this.store.get("text"));
    const index = parts.indexOf(old);
    if (index >= 0) {
      if (replacement) parts[index] = replacement; else parts.splice(index, 1);
    } else if (replacement) {
      parts.push(replacement);
    }
    return this.setText(parts.join(" "), { now: true });
  }

  /** The text with `ids` in its `id:` term (`-id:` with `exclude`): merged into the
   * one already there, so many posts make one term and one chip. */
  _withIds(ids, exclude) {
    const key = exclude ? "-id:" : "id:";
    const parts = tokens(this.store.get("text"));
    const at = parts.findIndex((part) => part.startsWith(key));
    const had = at >= 0 ? parts[at].slice(key.length).split(",").filter(Boolean) : [];
    const merged = exclude ? [...new Set([...had, ...ids.map(String)])] : ids.map(String);
    const term = `${key}${merged.join(",")}`;
    if (at >= 0) parts[at] = term; else parts.push(term);
    return parts.join(" ");
  }

  /** Search for exactly these posts (the rest of the search still applies). */
  onlyThese(ids) {
    return this.setText(this._withIds(this.portable(ids), false), { now: true });
  }

  /** Posts on screen, given by key (rows.js), as a search or a list can name them: by id
   * in one database; by md5 over several, the same picture on every site -- an id is
   * another picture on each. */
  portable(keys) {
    const posts = this.store.get("posts") || [];
    if (!this.multi) return idsOf(posts, keys);
    return keys.map((key) => rowOf(posts, key)?.md5 || rowOf(posts, key)?.id || key);
  }

  /** The picked posts, as a save is told of them: by id, or over several sites by their
   * keys, `site:id`, so each is saved from the site it is shown from. */
  pickedNames() {
    const keys = [...(this.store.get("picked") || [])];
    return (this.multi ? keys : idsOf(this.store.get("posts"), keys)).map(String);
  }

  /** Leave posts out of the search. The results are not reloaded: the posts leave the
   * grid at once, so several can be left out quickly; the panels follow the search. */
  async leaveOut(ids) {
    const query = this.query;
    if (query.top_n || query.shape) {
      // Which posts make "the first N" depends on the rest, so it is searched again.
      return this.setText(this._withIds(this.portable(ids), true), { now: true });
    }
    const text = this._withIds(this.portable(ids), true);
    const seq = ++this._parseSeq;
    this.store.set({ text });
    const parsed = await this.app.api.op("parse", { db: this.db, text });
    if (seq !== this._parseSeq) return null;
    const gone = new Set(ids);
    const before = this.store.get("posts") || [];
    const posts = before.filter((p) => !gone.has(keyOf(p)));
    const picked = new Set([...(this.store.get("picked") || [])].filter((id) => !gone.has(id)));
    this._shown = JSON.stringify(parsed.query);
    this._record(text);
    this._remember(text);
    this._settle?.();
    this.settled = Promise.resolve();
    this.store.set({
      query: parsed.query, terms: parsed.terms, problems: parsed.problems,
      posts, offset: posts.length, picked,
      count: Math.max(0, (this.store.get("count") || 0) - (before.length - posts.length)),
      selected: gone.has(this.store.get("selected")) ? null : this.store.get("selected"),
      revision: this.store.get("revision") + 1,
    });
    return null;
  }

  /** Add a term, replacing the same tag in another mode (`tag`, `-tag`, `~tag`). */
  addTerm(term) {
    const bare = term.replace(/^[-~]/, "");
    const parts = tokens(this.store.get("text")).filter((part) => part.replace(/^[-~]/, "") !== bare);
    parts.push(term);
    return this.setText(parts.join(" "), { now: true });
  }

  _accept(result, { keepText, delay }) {
    const patch = { query: result.query, terms: result.terms, problems: result.problems };
    if (!keepText && typeof result.text === "string") patch.text = result.text;
    this.store.set(patch);
    clearTimeout(this._timer);
    // Back to what is already shown: nothing to do.
    if (!this.store.get("idle") && JSON.stringify(result.query) === this._shown) return;
    if (delay > 0) this._timer = setTimeout(() => this.refresh(), delay);
    else this.refresh();
  }

  // -- history -----------------------------------------------------------------------

  get canUndo() { return this._history.length > 1; }
  get canRedo() { return this._future.length > 0; }
  /** When the change that undo() takes back was made. */
  get changedAt() { return this._times[this._times.length - 1] ?? 0; }

  undo() {
    if (!this.canUndo) return;
    this._future.push(this._history.pop());
    this._times.pop();
    this._go(this._history[this._history.length - 1]);
  }

  redo() {
    if (!this.canRedo) return;
    const next = this._future.pop();
    this._history.push(next);
    this._times.push(performance.now());
    this._go(next);
  }

  _go(text) {
    this._navigating = true;
    this.setText(text, { now: true });
  }

  _record(text) {
    if (this._navigating) { this._navigating = false; return; }
    if (this._history[this._history.length - 1] === text) return;
    this._history.push(text);
    this._times.push(performance.now());
    if (this._history.length > HISTORY) { this._history.shift(); this._times.shift(); }
    this._future = [];
  }

  // -- the answer --------------------------------------------------------------------

  /** Run the current query now (and again after the database changes). `settled` is
   * replaced before anyone hears of the new revision, so a panel that waits on it
   * always waits for this query's grid, not the last one's. */
  refresh() {
    clearTimeout(this._timer);
    this._shown = JSON.stringify(this.query);
    this._record(this.store.get("text"));
    this._remember(this.store.get("text"));
    let settle;
    const settled = new Promise((resolve) => { settle = resolve; });
    this._settle?.();
    this._settle = settle;
    this.settled = settled;
    this.store.set({ idle: false, revision: this.store.get("revision") + 1 });
    this._refreshNow();
  }

  async _refreshNow() {
    const seq = ++this._refreshSeq;
    const settle = this._settle;
    try {
      await this._countAndPage(seq, this.query);
    } finally {
      if (seq === this._refreshSeq) settle?.();
    }
  }

  async _countAndPage(seq, query) {
    // What was shown belongs to the previous query: clear it at once rather than
    // leave it looking like the answer to this one.
    this.store.set({ counting: true, error: null, selected: null, posts: [], offset: 0,
      hasMore: false, picked: new Set(), pickAnchor: null, liveCursor: null, livePlan: null });
    // A term that could not be read would leave the search wider than what was typed:
    // say so rather than search without it.
    const unread = (this.store.get("problems") || []).find((p) => p.severity === "error");
    if (unread) {
      const error = new Error(t("Not searched: {problem}. Correct or remove that term.", { problem: unread.message }));
      error.fieldPath = unread.field_path;
      this.store.set({ counting: false, count: null, total: null, error, diagnostics: [], siteCounts: null });
      return;
    }
    if (this.live) {
      this.store.set({ count: null, total: null, counting: false, diagnostics: [] });
      await this.loadPage(0);
      return;
    }
    if (this.multi) {
      try {
        const counted = await this.app.api.op("multi_counts", { ...this._multiArgs, query });
        if (seq !== this._refreshSeq) return;
        const sum = counted.sites.reduce((n, s) => n + (s.count || 0), 0);
        this.store.set({ count: counted.combined ?? sum, total: counted.total, counting: false,
          diagnostics: [], siteCounts: counted });
      } catch (err) {
        if (seq !== this._refreshSeq) return;
        this.store.set({ counting: false, count: null, error: err, posts: [], hasMore: false });
        return;
      }
      await this.loadPage(0);
      return;
    }
    this.store.set({ siteCounts: null });
    try {
      const counted = await this.app.api.op("count", { db: this.db, query }, { channel: "count", urgent: true });
      if (seq !== this._refreshSeq) return;
      this.store.set({ count: counted.count, total: counted.total, counting: false,
        diagnostics: counted.diagnostics });
    } catch (err) {
      if (seq !== this._refreshSeq) return;
      this.store.set({ counting: false, count: null, error: err, posts: [], hasMore: false });
      return;
    }
    await this.loadPage(0);
  }

  /** Load a page of results; offset 0 replaces what is shown, later ones append. */
  async loadPage(offset) {
    const seq = offset === 0 ? ++this._pageSeq : this._pageSeq;
    const revision = this.store.get("revision");
    this.store.set({ loading: true });
    if (this.live) return this._livePage(offset, seq, revision);
    try {
      const limit = this.app.settings.page_size || 60;
      const attributes = tileAttributes(this.app); // what the thumbnails' labels read
      const page = this.multi
        ? await this.app.api.op("multi_page", { ...this._multiArgs, query: this.query, offset, limit, attributes })
        : await this.app.api.op("page", { db: this.db, query: this.query, offset, limit, attributes },
          { channel: "page", urgent: true });
      if (seq !== this._pageSeq || revision !== this.store.get("revision")) return;
      const posts = offset === 0 ? page.posts : [...this.store.get("posts"), ...page.posts];
      this.store.set({ posts, offset: offset + page.posts.length, hasMore: page.has_more,
        loading: false, referrer: page.referrer });
    } catch (err) {
      if (seq !== this._pageSeq) return;
      this.store.set({ loading: false, error: err.status === 409 ? null : err });
    }
  }

  async _livePage(offset, seq, revision) {
    try {
      const page = await this.app.api.op("live_page", {
        db: this.db, query: this.query, size: this.app.settings.page_size || 60,
        cursor: offset === 0 ? null : this.store.get("liveCursor"), attributes: tileAttributes(this.app),
      });
      if (seq !== this._pageSeq || revision !== this.store.get("revision")) return;
      const posts = offset === 0 ? page.posts : [...this.store.get("posts"), ...page.posts];
      this.store.set({ posts, offset: posts.length, hasMore: page.cursor != null, loading: false,
        referrer: page.referrer, liveCursor: page.cursor,
        livePlan: { ...page.plan, notes: page.notes, filtered: page.filtered, order: page.order } });
    } catch (err) {
      if (seq !== this._pageSeq) return;
      this.store.set({ loading: false, error: err });
    }
  }

  loadMore() {
    if (this.store.get("loading") || !this.store.get("hasMore")) return;
    this.loadPage(this.store.get("offset"));
  }
}
