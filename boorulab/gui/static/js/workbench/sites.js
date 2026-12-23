// Which database to search, and searching several at once. The query stays written for
// the database chosen in the picker (the home one); "+ Sites" beside it adds others, and
// says how to combine them: images on any of them, on every one, only on the home one,
// on at least N of them, or by a rule an extension adds. Each image is one tile, badged with the databases holding it, and is the post of
// the site the preference names: the first in the order, the best-tagged, the
// highest-scored, or a rule an extension adds.

import { h, fill, num } from "../core/dom.js";
import { openPopover } from "../core/popover.js";

import { N_, t, tn } from "../core/i18n.js";
import { shapesTogether } from "./query.js";

/** A combine choice's name and its value: "at_least:2" is ["at_least", "2"]. */
function splitCombine(value) {
  const at = (value || "any").indexOf(":");
  return at < 0 ? [value || "any", ""] : [value.slice(0, at), value.slice(at + 1)];
}

/** A combine rule's label, its value filled in: "On at least 2 of them". */
export function combineLabel(app, value) {
  const [name, given] = splitCombine(value);
  const rule = (app.catalog?.combine || []).find((r) => r.name === name);
  return rule ? t(rule.label, { n: given, db: given }) : value;
}

/** The databases searched with the home one, how they combine, and whose post a
 * picture on several of them is, in the store. */
export function useSites(app, dbs, combine = app.store.get("combine") || "any", prefer = app.store.get("prefer") || "order") {
  app.store.set({ alsoDbs: dbs, combine, prefer });
  app.qc.refresh();
}

/** The database picker: built databases, and with `live` the sites searched live through
 * their APIs. Choosing one changes it for every screen. Hidden with nothing to choose. */
export function databasePicker(app, { live = true } = {}) {
  const select = h("select.select.db-select", { "aria-label": t("Database"),
    "data-tip": live ? t("Which database to search, or a site searched live through its API. Sources adds more.")
      : t("Which database. Sources adds more.") });
  const draw = () => {
    const dbs = (app.store.get("databases") || []).filter((d) => d.built && !d.busy);
    const sites = app.store.get("info")?.live || [];
    const shown = live ? sites : [];
    const current = app.store.get("db");
    const liveLabel = (s) => t("{site} · live", { site: s.title });
    // A live search chosen in the Workbench, on a screen that needs a database: said, not lost.
    const stray = current && !dbs.some((d) => d.name === current) && !shown.some((s) => s.name === current);
    const strayLabel = sites.find((s) => s.name === current);
    fill(select,
      stray ? h("option", { value: current, selected: true, disabled: true },
        strayLabel ? t("{source} (choose a database)", { source: liveLabel(strayLabel) }) : current) : null,
      h("optgroup", { label: t("Databases") }, dbs.map((d) => h("option", { value: d.name, selected: d.name === current }, d.name))),
      shown.length ? h("optgroup", { label: t("Search the site itself (live)") }, shown.map((s) => h("option",
        { value: s.name, selected: s.name === current, disabled: s.requires_auth && !s.has_key },
        s.requires_auth && !s.has_key ? t("{site} (needs a key)", { site: liveLabel(s) }) : liveLabel(s)))) : null);
    select.hidden = !stray && dbs.length + shown.length < 2;
  };
  select.addEventListener("change", () => app.emit("switch-db", select.value));
  app.store.on(["databases", "db", "info"], draw);
  draw();
  return select;
}

/** The first site a new user is offered: the first one listed (Safebooru) that answers
 * without an account, searched live -- nothing to download. Null if there is none. */
export function firstOpenSite(app) {
  return (app.store.get("info")?.live || []).find((s) => !s.requires_auth) || null;
}

/** The way in for someone with no database yet: that site, searched live in one click.
 * Nothing is asked of the site until they click. */
export function tryFirstSite(app, { primary = true } = {}) {
  const site = firstOpenSite(app);
  if (!site) return null;
  return h("div.stack",
    h("p.muted", t("Try {site} first: search it live, with nothing to download and no account.", { site: site.title })),
    h(primary ? "button.button.primary" : "button.button", { type: "button", onclick: () => app.emit("use-db", site.name) },
      t("Search {site} now", { site: site.title })));
}

/** "+ Sites", beside the picker: shown when there is more than one database. */
export function sitesButton(app) {
  const button = h("button.button.sites-button", { type: "button", "aria-haspopup": "dialog",
    "data-tip": t("Search other databases too, such as e621's exports together with a Danbooru fetch. You write the " +
      "search for the database chosen beside this, and the others are asked it in their own terms.") });
  const searchable = () => (app.store.get("databases") || [])
    .filter((d) => d.built && !d.busy && d.name !== app.store.get("db"));
  const draw = () => {
    const live = (app.store.get("db") || "").startsWith("live:");
    const also = app.store.get("alsoDbs") || [];
    button.hidden = live || searchable().length === 0;
    button.textContent = also.length ? `+ ${also.join(", ")}` : t("+ Sites");
    button.classList.toggle("primary-soft", also.length > 0);
  };
  button.addEventListener("click", () => {
    const body = h("div.stack.sites-popover");
    // The chosen sites, in the order they were ticked or moved: a picture on more than
    // one comes from the post the preference names -- in the grid, the save and a collection.
    const draw = () => {
      const focused = body.contains(document.activeElement) ? document.activeElement.dataset.key : null;
      const also = app.store.get("alsoDbs") || [];
      const how = app.store.get("combine") || "any";
      const boxes = searchable().map((d) => {
        const box = h("input", { type: "checkbox", checked: also.includes(d.name), dataset: { key: `box:${d.name}` } });
        box.addEventListener("change", () => {
          const now = (app.store.get("alsoDbs") || []).filter((n) => n !== d.name);
          useSites(app, box.checked ? [...now, d.name] : now);
          draw();
        });
        return h("label.check", box, ` ${d.name}`, h("span.muted", d.title || d.site ? ` (${d.title || d.site})` : ""));
      });
      const combine = combineChoices(app, how, also.length + 1, draw);
      const prefer = app.store.get("prefer") || "order";
      fill(body,
        h("p.field-help", h("strong", app.store.get("db")), " and:"), boxes,
        also.length && splitCombine(how)[0] !== "only" ? preferPicker(app, prefer, draw) : null,
        also.length ? siteOrder(app, also, draw, splitCombine(how)[0] !== "only" && prefer !== "order") : null,
        h("h4.subsection-title", t("Show images")), combine,
        also.length ? shapeTogether(app, draw) : null,
        h("p.field-help", t("Ratings are matched by meaning, which each site's file gives for its own. Tags are matched as " +
          "written, after each site's aliases are applied. Pools and post ids belong to one site.")));
      if (focused) body.querySelector(`[data-key="${CSS.escape(focused)}"]`)?.focus(); // i18n: code
    };
    draw();
    openPopover(button, body, { label: t("Search several databases"), width: "300px", align: "start" });
  });
  app.store.on(["databases", "db", "alsoDbs"], draw);
  // Another home database: the others are chosen again.
  app.store.on("db", () => { if ((app.store.get("alsoDbs") || []).length) app.store.set({ alsoDbs: [] }); });
  draw();
  return button;
}

/** Which pictures to show, by which databases hold them: a radio per rule from the
 * database's catalogue. A rule that takes a number ("on at least N of them") has a number
 * box, from 1 to how many databases are searched; one that takes a database's name, a list
 * of them. */
function combineChoices(app, how, searched, redraw) {
  const [current, value] = splitCombine(how);
  const rules = app.catalog?.combine || [];
  const names = [app.store.get("db"), ...(app.store.get("alsoDbs") || [])];
  return h("div.stack.combine", rules.map((rule) => {
    const chosen = rule.name === current;
    const fallback = rule.takes === "count" ? String(Math.min(2, searched)) : rule.takes === "database" ? names[1] || names[0] : "";
    const given = chosen && value ? value : fallback;
    const choose = (to) => {
      useSites(app, app.store.get("alsoDbs") || [], rule.takes ? `${rule.name}:${to}` : rule.name);
      redraw();
    };
    const radio = h("input", { type: "radio", name: "combine", value: rule.name, checked: chosen, dataset: { key: `combine:${rule.name}` } });
    radio.addEventListener("change", () => choose(given));
    let input = null;
    if (rule.takes === "count") {
      input = h("input.input", { type: "number", min: 1, max: searched, value: given, "aria-label": t("How many"),
        dataset: { key: `combine-n:${rule.name}` } });
      input.addEventListener("change", () => {
        const n = Math.max(1, Math.min(searched, parseInt(input.value, 10) || 1));
        choose(String(n));
      });
    } else if (rule.takes === "database") {
      input = h("select.select", { "aria-label": t("Database"), dataset: { key: `combine-db:${rule.name}` } },
        names.map((n) => h("option", { value: n, selected: n === given }, n)));
      input.addEventListener("change", () => choose(input.value));
    }
    const label = t(rule.label, { n: given, db: given });
    return h("label.check", { "data-tip": rule.help ? t(rule.help) : "" }, radio, ` ${label}`, input ? " " : null, input);
  }));
}

/** "Shape them together": the search's shaping steps and its "best N" run once, on
 * every site's pictures, rather than on each site's. Shown when the search has some;
 * ticked until it is unticked. */
function shapeTogether(app, redraw) {
  const query = app.store.get("query") || {};
  if (!(query.shape || []).length && query.top_n == null) return null;
  const box = h("input", { type: "checkbox", checked: shapesTogether(app.store), dataset: { key: "shape-across" } });
  box.addEventListener("change", () => {
    app.store.set({ shapeAcross: box.checked });
    app.qc.refresh();
    redraw();
  });
  return h("label.check", { "data-tip": t("Steps such as “at most 3 per artist” and the best N count every site's " +
    "pictures together, matching artists by name, rather than each site's pictures on their own.") },
  box, ` ${t("Shape them together")}`);
}

/** Whose post a picture on several sites is: a rule from the database's catalogue --
 * the order alone, or one that compares the posts, the order breaking a tie. */
function preferPicker(app, prefer, redraw) {
  const rules = app.catalog?.prefer || [];
  if (rules.length < 2) return null;
  const chosen = rules.find((r) => r.name === prefer) || rules[0];
  const select = h("select.select", { "aria-label": t("When several have a picture, take the post"),
    "data-tip": chosen.help ? t(chosen.help) : "", dataset: { key: "prefer" } },
  rules.map((r) => h("option", { value: r.name, selected: r.name === chosen.name }, t(r.label))));
  select.addEventListener("change", () => {
    useSites(app, app.store.get("alsoDbs") || [], app.store.get("combine") || "any", select.value);
    redraw();
  });
  return h("label.stack", h("span.subsection-title", t("When several have a picture, take the post")), select);
}

/** Which site a picture comes from when several have it: the database in the picker
 * first, then the others in this order, each with buttons to move it, from the keyboard
 * as well as the mouse. With ``ties``, the order only settles what the preference leaves
 * equal. */
function siteOrder(app, also, redraw, ties = false) {
  const move = (index, by) => {
    const now = [...(app.store.get("alsoDbs") || [])];
    const [name] = now.splice(index, 1);
    now.splice(index + by, 0, name);
    useSites(app, now);
    redraw();
  };
  const step = (name, index, by, symbol, label) => h("button.button.small", {
    type: "button", disabled: index + by < 0 || index + by >= also.length,
    "aria-label": t(label, { site: name }), "data-tip": t(label, { site: name }), dataset: { key: `${by < 0 ? "up" : "down"}:${name}` },
    onclick: () => move(index, by) }, symbol);
  return h("div.stack",
    h("h4.subsection-title", { "data-tip": t("To put another site first, choose it in the database picker.") },
      ties ? t("Where the posts are equal, take the first, in this order:") : t("Take each picture from, in this order:")),
    h("ol.site-order",
      h("li", h("span.site-order-name", app.store.get("db"))),
      also.map((name, index) => h("li", h("span.site-order-name", name),
        step(name, index, -1, "↑", N_("Move {site} up")), step(name, index, 1, "↓", N_("Move {site} down"))))));
}

/** A tile's badges: the databases holding the image, when several are searched. */
/** A several-site search's posts by site: "200 from e621, 82 from danbooru". */
export function sitesLine(sites) {
  const parts = Object.entries(sites || {}).filter(([, n]) => n > 0);
  if (!parts.length) return null;
  return h("p.muted", { "data-tip": t("A picture on more than one site comes from the post + Sites says to take.") },
    parts.map(([db, n]) => t("{n} from {site}", { n: num(n), site: db })).join(", "));
}

export function siteBadges(post) {
  if (!post.sites || post.sites.length < 1) return null;
  return h("span.tile-sites", { "data-tip": t("On {sites}", { sites: post.sites.join(", ") }) },
    post.sites.map((s) => h("span.site-badge", s)));
}

/** The per-site counts, for the Funnel. */
export function siteCounts(app, el) {
  const counts = app.store.get("siteCounts");
  if (!counts) { fill(el); return; }
  fill(el, h("ul.plain.site-counts", counts.sites.map((s) => h("li",
    h("span.site-count-row", h("span", s.db), h("strong", s.count == null ? "–" : s.count.toLocaleString())),
    s.notes.length ? h("span.field-help", s.notes.join(" ")) : null))),
  h("p.field-help", counts.combined == null
    ? t("Too many to compare by image. Each database's count is shown above.")
    : combinedLine(app, counts.combined)));
}

/** How many distinct images the combined results hold, in words. */
function combinedLine(app, n) {
  const how = app.store.get("combine") || "any";
  const said = {
    any: () => tn("{n} distinct image on any of them.", "{n} distinct images on any of them.", n),
    every: () => tn("{n} distinct image on every one.", "{n} distinct images on every one.", n),
    only: () => tn("{n} distinct image only on {db}.", "{n} distinct images only on {db}.", n, { db: app.store.get("db") }),
  }[how];
  return said ? said() : tn("{n} distinct image: {rule}.", "{n} distinct images: {rule}.", n, { rule: combineLabel(app, how) });
}
