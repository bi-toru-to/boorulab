// Layouts you arrange yourself. A layout is which panels sit in which dock, in what
// order, and how wide (or tall) each dock is. Moving a panel or resizing a dock changes
// the layout in use and is kept: your own layouts directly, a built-in one as your
// version of it, until "Reset" brings the original back. "Save as a new layout…" keeps
// the current arrangement under a name. All of it lives in settings.layouts.

import { h } from "./core/dom.js";
import { openDialog, confirmDialog } from "./core/dialog.js";

import { t } from "./core/i18n.js";
const DOCKS = ["left", "right", "bottom"];

/** Your own layouts, registered beside the built-in ones (and gone when deleted). */
export function registerUserLayouts(app) {
  const saved = app.settings.layouts || {};
  for (const layout of app.sorted("layouts").filter((l) => l.user && !saved[l.id])) app.remove("layouts", layout.id);
  let order = 60;
  for (const [id, entry] of Object.entries(saved)) {
    if (!entry.user) continue;
    const known = app.contrib.layouts.get(id);
    if (known && known.label === entry.label && JSON.stringify(known.docks) === JSON.stringify(entry.docks)) continue;
    app.registerLayout({ id, label: entry.label, order: order++, user: true, docks: entry.docks, sizes: entry.sizes,
      help: t("Your layout. Drag a panel's title to move it; right-click the title for more.") });
  }
}

/** The layout as it is to be shown: the registered one, with your changes to it. */
export function effectiveLayout(app, id) {
  const base = app.contrib.layouts.get(id) || app.sorted("layouts")[0];
  const mine = (app.settings.layouts || {})[base.id] || {};
  return { ...base, docks: mine.docks || base.docks, sizes: { ...(base.sizes || {}), ...(mine.sizes || {}) },
    modified: !base.user && !!(mine.docks || mine.sizes) };
}

function saveEntry(app, id, patch) {
  const layouts = { ...(app.settings.layouts || {}) };
  layouts[id] = { ...(layouts[id] || {}), ...patch };
  return app.saveSettings({ layouts });
}

/** Keep a new arrangement of the layout in use. */
export function saveArrangement(app, id, docks) {
  const clean = Object.fromEntries(DOCKS.map((d) => [d, [...(docks[d] || [])]]));
  return saveEntry(app, id, { docks: clean });
}

/** Keep a dock's new size for the layout in use. */
export function saveSize(app, id, dock, px) {
  const current = (app.settings.layouts || {})[id]?.sizes || {};
  return saveEntry(app, id, { sizes: { ...current, [dock]: Math.round(px) } });
}

function nameDialog(title, value, confirm, onName) {
  const input = h("input.input", { value, "aria-label": t("Name"), maxlength: 40, required: true });
  let dialog = null;
  const form = h("form.stack", { onsubmit: (event) => {
    event.preventDefault();
    const name = input.value.trim();
    if (!name) return;
    dialog.close();
    onName(name);
  } }, h("div.field", h("label.field-label", t("Name")), input), h("div.button-row", h("button.button.primary", { type: "submit" }, confirm)));
  dialog = openDialog({ title, size: "s", body: form });
  input.select();
}

export function saveLayoutAs(app) {
  const current = effectiveLayout(app, app.settings.layout);
  nameDialog(t("Save as a new layout"), `${current.label} (mine)`, t("Save the layout"), async (label) => {
    const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "layout";
    let id = `user-${slug}`;
    for (let n = 2; app.contrib.layouts.has(id) && !(app.settings.layouts || {})[id]?.user; n++) id = `user-${slug}-${n}`; // i18n: code
    const layouts = { ...(app.settings.layouts || {}),
      [id]: { user: true, label, docks: current.docks, sizes: current.sizes } };
    await app.saveSettings({ layouts, layout: id });
    registerUserLayouts(app);
    app.emit("use-layout", id);
    app.toast(t("Saved as “{name}”.", { name: label }), "ok");
  });
}

export function renameLayout(app, id) {
  const entry = (app.settings.layouts || {})[id];
  if (!entry?.user) return;
  nameDialog(t("Rename the layout"), entry.label, t("Rename"), async (label) => {
    await saveEntry(app, id, { label });
    registerUserLayouts(app);
  });
}

export async function deleteLayout(app, id) {
  const entry = (app.settings.layouts || {})[id];
  if (!entry?.user) return;
  const ok = await confirmDialog({ title: t("Delete the layout “{name}”?", { name: entry.label }), confirm: t("Delete"),
    body: t("Its panels stay available in every other layout.") });
  if (!ok) return;
  const layouts = { ...(app.settings.layouts || {}) };
  delete layouts[id];
  const next = app.settings.layout === id ? "curate" : app.settings.layout;
  await app.saveSettings({ layouts, layout: next });
  registerUserLayouts(app);
  app.emit("use-layout", next);
}

/** A built-in layout as it came: your changes to it are dropped. */
export async function resetLayout(app, id) {
  const layouts = { ...(app.settings.layouts || {}) };
  if (!layouts[id] || layouts[id].user) return;
  delete layouts[id];
  await app.saveSettings({ layouts });
  app.emit("use-layout", id);
}
