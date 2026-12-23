// The Workbench screen: a thin toolbar (search bar, result views, actions), then the
// results between the docks. The layout (Browse, Curate, Save, yours, or one an
// extension adds) decides which panels are docked; moving a panel or resizing a dock
// is kept with the layout. View in the menu hides the search bar or either side's
// panels. In a narrow window (under 900 px, or a wider one zoomed in) the side panels
// don't fit beside the results: each side is a drawer over them, opened from the
// toolbar or by the same View commands.

import { h, clear } from "../core/dom.js";
import { Docks, splitter } from "../core/layout.js";
import { searchBar } from "./search.js";
import { actionButtons, pickedBadge } from "./actions.js";
import { databasePicker, sitesButton } from "./sites.js";
import { openLightbox } from "./lightbox.js";
import { effectiveLayout, saveArrangement, saveSize } from "../layouts.js";

import { t } from "../core/i18n.js";
function viewTabs(app, show) {
  const tabs = h("div.segmented.view-tabs", { role: "tablist", "aria-label": t("Show results as") });
  const draw = () => {
    clear(tabs);
    for (const view of app.sorted("views")) {
      tabs.append(h("button.segment", { type: "button", role: "tab", dataset: { view: view.id },
        "aria-selected": String(view.id === app.store.get("view")), "data-tip": view.help,
        onclick: () => show(view.id) }, view.label));
    }
  };
  app.store.on("view", draw);
  app.on("contribution", ({ kind }) => { if (kind === "views") draw(); });
  draw();
  return tabs;
}

function resultsArea(app) {
  const body = h("div.view-body", { role: "tabpanel" });
  let current = null;
  const show = (id) => {
    const spec = app.contrib.views.get(id) || app.sorted("views")[0];
    if (!spec || (current && app.store.get("view") === spec.id)) return;
    try { current?.destroy?.(); } catch (err) { console.error(err); }
    clear(body);
    app.store.set({ view: spec.id });
    current = app.guard(body, spec.label, () => spec.render(body, app));
  };
  app.on("use-view", show);
  return { element: h("main.results", { "aria-label": t("Results") }, body), show };
}

/** Whether the window is too narrow for panels beside the results (app.css). */
export const NARROW = "(max-width: 900px)"; // i18n: code

/** The side docks as drawers, for a narrow window: a button a side in the toolbar. One
 * drawer is open at a time; its button or Escape closes it and takes the focus back.
 * The classes do nothing in a wide window, where the docks stand beside the results. */
export function drawers(root, docks, { narrow = () => window.matchMedia(NARROW).matches,
  nextFrame = (fn) => requestAnimationFrame(() => setTimeout(fn, 0)) } = {}) {
  const sides = ["left", "right"];
  const buttons = {};
  const isOpen = (side) => root.classList.contains(`open-${side}`);
  const onKey = (event) => {
    const side = sides.find(isOpen);
    if (event.key !== "Escape" || !side || !narrow()) return;
    // What is open in front of the drawer closes first, the search's suggestions too; and help
    // mode, whose message says that Escape leaves it, is left before the drawer is.
    if (document.querySelector("body.help-mode, .scrim, .popover, .menu, .suggestions:not([hidden])")) return; // i18n: code
    event.stopPropagation();
    event.preventDefault();
    // The focus now, the change a frame later, as when the button itself is pressed: NVDA
    // reads the button as the focus finds it, then says "collapsed". Both in the same
    // moment, it reads the button as "expanded" and never hears the change; changed first,
    // the focus falls to the page while the drawer closes and NVDA reads the results.
    buttons[side].focus();
    nextFrame(() => set(side, false));
  };
  const set = (side, open) => {
    root.classList.toggle(`open-${side}`, open);
    buttons[side].setAttribute("aria-expanded", String(open));
    document.removeEventListener("keydown", onKey, true);
    if (sides.some(isOpen)) document.addEventListener("keydown", onKey, true);
  };
  const toggle = (side) => {
    const open = !isOpen(side);
    for (const each of sides) set(each, false);
    set(side, open);
    if (open) {
      // Into the drawer, so the next Tab is its first control.
      docks[side].tabIndex = -1;
      docks[side].focus();
    }
  };
  for (const side of sides) {
    const label = side === "left" ? t("Left panels") : t("Right panels");
    docks[side].id ||= `dock-${side}`;
    buttons[side] = h("button.button.drawer-toggle", { type: "button", dataset: { side },
      "aria-expanded": "false", "aria-controls": docks[side].id,
      "data-tip": side === "left" ? t("Show or hide the left panels") : t("Show or hide the right panels"),
      onclick: () => toggle(side) }, label);
  }
  return { element: h("div.drawer-toggles", buttons.left, buttons.right), toggle, narrow };
}

export function workbenchScreen(container, app) {
  const root = h("div.workbench");
  const current = () => docks.layout?.id || app.settings.layout;
  const docks = new Docks(app, root, { onArrange: (arrangement) => saveArrangement(app, current(), arrangement) });
  const sized = (dock) => (px) => saveSize(app, current(), dock, px);
  const results = resultsArea(app);
  const offs = [];
  const side = drawers(root, docks.elements);
  // View > Left panels and its shortcut, where the panels are drawers.
  app.on("drawer", (which) => side.toggle(which));
  const toolbar = h("div.toolbar", { role: "region", "aria-label": t("Search") },
    side.element, h("div.source-picker", databasePicker(app), sitesButton(app)),
    searchBar(app, offs), viewTabs(app, results.show), h("div.spacer"), pickedBadge(app),
    actionButtons(app));
  const body = h("div.wb-body",
    docks.elements.left, splitter(root, "--dock-left", { side: "left", min: 200, max: 520, onChange: sized("left") }),
    results.element,
    splitter(root, "--dock-right", { side: "right", min: 220, max: 560, onChange: sized("right") }), docks.elements.right);
  const bottom = h("div.wb-bottom",
    splitter(root, "--dock-bottom", { side: "bottom", min: 120, max: 520, onChange: sized("bottom") }), docks.elements.bottom);
  root.append(toolbar, body, bottom);
  container.append(root);

  const applyVisibility = (state) => {
    const s = state.settings || {};
    root.classList.toggle("no-search", s.search_bar === false);
    root.classList.toggle("no-left", s.left_panels === false);
    root.classList.toggle("no-right", s.right_panels === false);
  };
  app.store.on("settings", applyVisibility);
  applyVisibility(app.store.state);

  const applyLayout = (id) => docks.apply(effectiveLayout(app, id));
  app.on("use-layout", applyLayout);
  // Moving panels from a menu: their title's right-click menu, or View > Panels.
  app.on("panel-move", ({ id, dock, by }) => (by ? docks.shift(id, by) : docks.move(id, dock ?? null)));
  app.on("panel-toggle", (id) => {
    const placed = Object.values(docks.arrangement()).some((ids) => ids.includes(id));
    docks.move(id, placed ? null : (docks.arrangement().right.length || !docks.arrangement().left.length ? "right" : "left"));
  });
  app.on("enlarge", (id) => openLightbox(app, id));
  results.show(app.sorted("views")[0]?.id);
  applyLayout(app.settings.layout);
  return {};
}
