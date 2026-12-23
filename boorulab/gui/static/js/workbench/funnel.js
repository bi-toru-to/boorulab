// The count and the funnel: how many posts the query selects, of how many, and what
// each filter step removed, measured (the same numbers as `boorulab query --explain`).
// The Funnel panel shows it in full; the count also sits in the menu bar, so it is in
// view whatever the layout.

import { h, clear, num, short, fill } from "../core/dom.js";
import { lazyPanel } from "../core/layout.js";
import { loadingBar, setLoading } from "./panels.js";
import { siteCounts } from "./sites.js";

import { t, tn } from "../core/i18n.js";
function share(count, total) {
  return count && total ? Math.max(0.004, Math.log10(count + 1) / Math.log10(total + 1)) : 0;
}

/** How much of the catalogue a count is, rounded to what a reader needs: a whole
 *  percentage from 10%, one decimal from 1%, below that "about 1 post in N". */
export function plainShare(count, total) {
  if (!count || !total) return { pct: "0" };
  const pct = 100 * count / total;
  if (pct >= 10) return { pct: String(Math.round(pct)) };
  if (pct >= 1) return { pct: pct.toFixed(1) };
  const n = total / count;
  const step = 10 ** Math.max(0, Math.floor(Math.log10(n)) - 1);  // two significant figures
  return { inN: num(Math.round(n / step) * step) };
}

/** What the search's checks found worth saying -- an old name searched for as the tag it
 *  became, a rare tag that reads as a slip for one used far more, an exclusion that gave
 *  way -- as a list, the site's names as the site has them; null when there is nothing. */
export function searchNotes(diagnostics) {
  if (!diagnostics?.length) return null;
  return h("ul.search-notes", diagnostics.map((d) =>
    h("li.search-note", { "data-severity": d.severity === "info" ? "info" : "warn" }, d.message)));
}

/** The notes of a database search, once counted: none for a live search, several
 *  databases (each says its own in the Funnel) or one that failed. */
function notesOf(state) {
  const live = (state.db || "").startsWith("live:");
  return state.idle || state.error || state.counting || live || state.siteCounts ? [] : state.diagnostics || [];
}

/** What a several-site count or Stats is when the sites select too many to compare. */
export function countedApart() {
  return t("Too many posts to compare the sites by image. Each site's posts are counted on their own, " +
    "so a picture on more than one site is counted on each.");
}

/** The compact count for the menu bar. */
export function countBadge(app) {
  const el = h("output.count-badge", { "aria-live": "polite" });
  const draw = (state) => {
    el.classList.toggle("is-busy", !!state.counting);
    if (state.idle) { el.textContent = ""; el.dataset.tip = ""; return; }
    if ((state.db || "").startsWith("live:")) {
      el.textContent = state.error ? "–" : t("live: {n} shown", { n: num((state.posts || []).length) });
      el.dataset.tip = t("A live search of the site. Pages arrive as you scroll, and the site gives no total. " +
        "Keep these… fetches the tags and details of its posts into a database.");
      return;
    }
    if (state.siteCounts && (state.alsoDbs || []).length) {
      const sites = state.siteCounts.sites;
      // Too many to compare by image, the count is each site's own added up, as Stats
      // and the Funnel give it; the tip says so.
      el.textContent = state.error ? "–" : state.counting ? t("counting…")
        : tn("{count} on {n} database", "{count} on {n} databases", sites.length, { count: num(state.count) });
      const each = sites.map((s) => `${s.db}: ${s.count == null ? "–" : num(s.count)}`).join(" · ");
      el.dataset.tip = state.siteCounts.combined == null ? `${each}. ${countedApart()}` : each;
      return;
    }
    el.textContent = state.error ? "–" : state.counting ? t("counting…")
      : t("{count} of {total}", { count: num(state.count), total: short(state.total) });
    if (state.count != null && state.total) {
      const part = plainShare(state.count, state.total), n = { count: num(state.count), total: num(state.total) };
      el.dataset.tip = part.inN
        ? t("{count} of {total} posts: about 1 post in {n}.", { ...n, n: part.inN })
        : t("{count} of {total} posts: {pct}% of the catalogue.", { ...n, pct: part.pct });
    } else el.dataset.tip = "";
    // A note on the search shows here too, for a layout without the Funnel panel.
    const notes = notesOf(state);
    el.classList.toggle("has-notes", notes.length > 0);
    el.classList.toggle("has-warning", notes.some((d) => d.severity !== "info"));
    if (notes.length) el.dataset.tip = [el.dataset.tip, ...notes.map((d) => d.message)].filter(Boolean).join(" · ");
  };
  app.store.on(["count", "total", "counting", "error", "idle", "posts", "db", "siteCounts", "alsoDbs",
    "diagnostics"], draw);
  draw(app.store.state);
  return el;
}

/** The order a live search's posts come in, after what it asked the site: a site that
 * lists in an order of its own ("site") is neither newest nor oldest first. */
export function liveOrder(order) {
  if (order === "oldest") return t(" (oldest first)");
  return order === "site" ? t(" (in the site's own order)") : t(" (newest first)");
}

/** What a live search asked the site, and what it checked here or cannot do. */
function livePlan(app, steps) {
  const plan = app.store.get("livePlan");
  if (!plan) { clear(steps); return; }
  fill(steps, h("ul.plain", h("li.funnel-live", h("strong", t("Asked the site: ")), h("code", plan.search || t("(every post)")),
      liveOrder(plan.order)),
    plan.checked_here.length ? h("li.funnel-live", h("strong", t("Checked on each page: ")), plan.checked_here.join("; ")) : null,
    plan.later.length ? h("li.funnel-live", h("strong", t("Needs a database: ")), plan.later.join("; ")) : null,
    plan.notes.map((n) => h("li.funnel-live.muted", n)),
    h("li.funnel-live", h("button.link-button", { type: "button", onclick: () => app.emit("live-keep") },
      t("Keep these…")))));
}

export function funnelPanel(container, app) {
  const countEl = h("output.count", { "aria-live": "polite" }, "–");
  const ofEl = h("span.count-of");
  const meter = h("div.funnel-bar", { "aria-hidden": "true" }, h("div.funnel-fill"));
  const steps = h("ol.funnel-steps");
  // A live search's plan, or several databases' counts, in place of the steps.
  const other = h("div.funnel-other");
  // What the search's checks say of it, above the steps that explain the count.
  const notes = h("div.funnel-notes");
  container.append(loadingBar(), h("div.funnel-line", countEl, ofEl), meter, notes, steps, other);
  const drawNotes = (state) => fill(notes, searchNotes(notesOf(state)));
  let seq = 0;

  const drawCount = (state) => {
    if ((state.db || "").startsWith("live:")) {
      countEl.textContent = state.idle || state.error ? "–" : "live";
      ofEl.textContent = state.idle ? "" : t("{n} shown so far", { n: num((state.posts || []).length) });
      meter.firstChild.style.setProperty("width", "0%");
      return;
    }
    countEl.textContent = state.idle || state.error ? "–" : num(state.count);
    ofEl.textContent = state.total ? t("of {total}", { total: num(state.total) }) : "";
    meter.firstChild.style.setProperty("width", `${(share(state.count, state.total) * 100).toFixed(1)}%`);
    const part = state.count != null && state.total ? plainShare(state.count, state.total) : null;
    meter.dataset.tip = !part ? ""
      : part.inN ? t("About 1 post in {n} (the bar is logarithmic)", { n: part.inN })
      : t("{pct}% of the catalogue (the bar is logarithmic)", { pct: part.pct });
  };

  const drawSteps = (rows) => {
    clear(steps);
    const first = rows[0]?.rows || 1;
    for (const row of rows) {
      const kept = Math.log10((row.rows || 0) + 1) / Math.log10(first + 1);
      steps.append(h("li.funnel-step", {
        tabindex: 0,
        "data-tip": row.order === 0 ? t("Every post in the database.")
          : t("{step}: kept {kept}, removed {removed}. Quick filters run before slow ones, so the steps are in that order.",
            { step: row.description, kept: num(row.rows), removed: num(row.removed) }),
      },
      h("span.step-name", row.order === 0 ? t("All posts") : row.description),
      h("span.step-rows", short(row.rows)),
      h("span.step-removed", row.removed ? `−${short(row.removed)}` : ""),
      h("span.step-bar", h("span.step-kept", { style: { width: `${(kept * 100).toFixed(1)}%` } }))));
    }
  };

  const load = async () => {
    const mine = ++seq;
    if (app.store.get("idle")) { clear(steps); return; }
    clear(other);
    if (app.qc.live) { await app.qc.settled; if (mine === seq) { clear(steps); livePlan(app, other); } return; }
    if (app.qc.multi) { await app.qc.settled; if (mine === seq) { clear(steps); siteCounts(app, other); } return; }
    setLoading(container, true);
    try {
      await app.qc.settled;
      if (mine !== seq) return;
      if (app.store.get("error")) { clear(steps); return; }
      const { steps: rows } = await app.memo("explain",
        { db: app.store.get("db"), query: app.store.get("query") }, { channel: "explain" });
      if (mine === seq) drawSteps(rows);
    } catch (err) {
      if (mine === seq && err.status !== 409) fill(steps, h("li.funnel-error", err.message));
    } finally {
      if (mine === seq) setLoading(container, false);
    }
  };
  const lazy = lazyPanel({ key: () => `${app.store.get("db")} ${app.store.get("revision")}`, load });
  const offs = [
    app.store.on(["count", "total", "counting", "error", "idle", "posts", "db"], drawCount),
    app.store.on(["diagnostics", "counting", "error", "idle", "db", "siteCounts"], drawNotes),
    app.store.on("revision", () => lazy.refresh()),
    app.store.on("livePlan", () => { if (app.qc.live && lazy.visible) livePlan(app, other); }),
    app.store.on("siteCounts", () => { if (app.qc.multi && lazy.visible) siteCounts(app, other); }),
  ];
  drawCount(app.store.state);
  drawNotes(app.store.state);
  return { show: lazy.show, hide: lazy.hide, destroy() { offs.forEach((off) => off()); } };
}
