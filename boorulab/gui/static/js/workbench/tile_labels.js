// What a thumbnail says about its post -- its id, score, favourites, rating and so on --
// each a contributed tile label (app.registerTileLabel), shown as View → Thumbnail labels
// picks. How they look is the theme's: each icon is a --icon-* token and a rating's colour
// a --rating-* token (css/tokens.css), so a theme changes them without code.

import { h, short, bytes } from "../core/dom.js";

import { N_, t } from "../core/i18n.js";
/** Media kinds with an icon of their own; any other is written out. */
const MEDIA_ICONS = new Set(["video", "animation", "flash"]);

/**
 * The labels the app comes with. Each is {id, label, help, order, text(post) -> string |
 * null, icon?(post) -> token name, level?(post), iconReplaces?, attributes?, when?(app)}:
 * `text` null hides the label for that post; `icon` names a --icon-<name> token; `level`
 * sets data-level, which the theme colours; `iconReplaces` shows the icon instead of the
 * text when icons are on. `attributes` are post attributes the page is asked for -- any
 * the library or an extension registered -- which `text` reads from `post.attrs`; one a
 * search cannot give is left out of attrs. `when` offers the label only where it applies.
 */
export const TILE_LABELS = [
  { id: "id", label: N_("Post id"), order: 10, icon: () => "id", text: (p) => String(p.id) },
  { id: "rating", label: N_("Rating"), order: 20, help: N_("The rating's letter, coloured by what it means."),
    text: (p) => (p.rating_code || p.rating?.[0] || "").toUpperCase() || null, level: (p) => p.rating_level },
  { id: "score", label: N_("Score"), order: 30, icon: (p) => (p.score < 0 ? "score-down" : "score"),
    text: (p) => (p.score == null ? null : short(p.score)) },
  { id: "favorites", label: N_("Favourites"), order: 40, icon: () => "favorites",
    text: (p) => (p.fav_count == null ? null : short(p.fav_count)) },
  { id: "media", label: N_("Video or animation"), order: 50, iconReplaces: true,
    help: N_("Shown for anything but a still image."),
    icon: (p) => (MEDIA_ICONS.has(p.media) ? `media-${p.media}` : null),
    text: (p) => (p.media && p.media !== "image" ? p.media : null) },
  { id: "pool", label: N_("Pool"), order: 55, icon: () => "pool", attributes: ["pool", "pools"],
    help: N_("The pool a post was found through, else the first it is in."),
    when: (app) => !!app.catalog?.has_pools,
    text: (p) => (p.attrs?.pool || p.attrs?.pools?.[0] || "").replace(/_/g, " ") || null },
  { id: "type", label: N_("File type"), order: 60, text: (p) => (p.ext ? p.ext.toUpperCase() : null) },
  { id: "pixels", label: N_("Pixels"), order: 70, icon: () => "pixels",
    text: (p) => (p.width ? `${p.width}×${p.height}` : null) },
  { id: "size", label: N_("File size"), order: 80, icon: () => "size",
    text: (p) => (p.file_size ? bytes(p.file_size) : null) },
  { id: "uploaded", label: N_("Upload date"), order: 90, icon: () => "uploaded",
    text: (p) => (p.created_at || "").slice(0, 10) || null },
];

/** The labels shown before any are picked: as the grid has always been. */
export const DEFAULT_TILE_LABELS = ["score", "media"];

/** What a post's labels say, in the labels' order, as plain data: {id, text, icon, level,
 * iconReplaces}. A label that fails, or has nothing to say for the post, is left out. */
export function tileLabels(post, labels, chosen) {
  const on = new Set(chosen ?? DEFAULT_TILE_LABELS);
  const out = [];
  for (const label of labels) {
    if (!on.has(label.id)) continue;
    let text, icon, level;
    try {
      text = label.text(post);
      icon = label.icon?.(post) ?? null;
      level = label.level?.(post) ?? null;
    } catch { continue; }
    if (text == null || text === "") continue;
    out.push({ id: label.id, text: String(text), icon, level, iconReplaces: !!(label.iconReplaces && icon) });
  }
  return out;
}

/** The labels this app can offer now: each one whose `when` allows it. */
export function offeredLabels(app) {
  return app.sorted("tileLabels").filter((l) => !l.when || l.when(app));
}

/** The attributes the chosen labels read: what a page of posts is asked to carry. */
export function tileAttributes(app) {
  const chosen = new Set(app.settings.tile_labels ?? DEFAULT_TILE_LABELS);
  return [...new Set(offeredLabels(app).filter((l) => chosen.has(l.id)).flatMap((l) => l.attributes || []))].sort();
}

/** A tile's labels as elements. Whether icons and colours show is the grid's class. */
export function labelStrip(app, post) {
  return h("span.tile-meta", tileLabels(post, offeredLabels(app), app.settings.tile_labels).map((l) =>
    h("span.tile-label", { class: l.iconReplaces ? "icon-replaces" : undefined,
      dataset: l.level ? { label: l.id, level: l.level } : { label: l.id } },
    l.icon ? h("span.tile-icon", { dataset: { icon: l.icon }, "aria-hidden": "true" }) : null,
    h("span.tile-label-text", l.text))));
}

/** Show a label on every tile, or stop showing it. */
export function toggleTileLabel(app, id, on = !(app.settings.tile_labels ?? DEFAULT_TILE_LABELS).includes(id)) {
  const now = (app.settings.tile_labels ?? DEFAULT_TILE_LABELS).filter((x) => x !== id);
  return app.saveSettings({ tile_labels: on ? [...now, id] : now });
}

/** View → Thumbnail labels: each label, then whether icons and colours show. */
export function tileLabelMenu(app) {
  const chosen = app.settings.tile_labels ?? DEFAULT_TILE_LABELS;
  return [
    ...offeredLabels(app).map((l) => ({ label: l.label, help: l.help, checked: chosen.includes(l.id),
      run: () => toggleTileLabel(app, l.id) })),
    { separator: true },
    { label: t("Icons"), checked: app.settings.tile_label_icons !== false, help: t("e.g. ▲ before a score, ★ before favourites."),
      run: () => app.saveSettings({ tile_label_icons: app.settings.tile_label_icons === false }) },
    { label: t("Rating colours"), checked: app.settings.tile_label_colors !== false,
      help: t("A rating's letter on a colour by what it means, e.g. a red E for explicit."),
      run: () => app.saveSettings({ tile_label_colors: app.settings.tile_label_colors === false }) },
  ];
}

/** The grid's look for its labels, from the settings. */
export function labelStyle(grid, settings) {
  grid.classList.toggle("label-icons", settings.tile_label_icons !== false);
  grid.classList.toggle("label-colors", settings.tile_label_colors !== false);
}
