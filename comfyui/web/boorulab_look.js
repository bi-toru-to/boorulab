// How BooruLab's nodes look on the canvas: a colour for what each node does, and one
// line under its settings saying what the last run found. Nothing here touches
// ComfyUI's app object, so the tests (tests/js/comfyui_look.test.mjs) run this very code.
//
//   search  blue    finds posts (Posts, Posts from Site Search)
//   load    green   brings their files in (Load Images, Load Videos)
//   text    purple  works with tags and prompts
//   save    cyan    writes to disk (Save a Collection)
//
// The values are ComfyUI's own node colour presets, so every colour theme already
// knows how to show them.

export const LOOK_COLORS = {
  search: { color: "#223", bgcolor: "#335" },
  load: { color: "#232", bgcolor: "#353" },
  text: { color: "#323", bgcolor: "#535" },
  save: { color: "#233", bgcolor: "#355" },
};

export const NODE_ROLES = {
  BooruLabPosts: "search",
  BooruLabSiteSearch: "search",
  BooruLabLoadImages: "load",
  BooruLabLoadVideos: "load",
  BooruLabTagsToPrompt: "text",
  BooruLabCheckPrompt: "text",
  BooruLabAssociatedTags: "text",
  BooruLabSaveCollection: "save",
};

/** The summary line's text colour, and the one for a line that reports something left out. */
export const SUMMARY_COLOR = "#c8d0d8";
export const SUMMARY_WARN_COLOR = "#ffc070";
export const SUMMARY_WIDGET = "boorulab_summary";

/** The role of a node class, or null for a node that is not BooruLab's. */
export const roleOf = (comfyClass) => NODE_ROLES[comfyClass] || null;

/** Colour a new node by its role. A node that already has a colour -- the user's, or one
 * a saved workflow restored -- keeps it. */
export function applyLook(node) {
  const role = roleOf(node.comfyClass || node.type);
  if (!role || node.color || node.bgcolor) return false;
  Object.assign(node, LOOK_COLORS[role]);
  return true;
}

/** ``text`` cut to ``width`` with an ellipsis, measured by the canvas it is drawn on. */
export function fitText(ctx, text, width) {
  if (ctx.measureText(text).width <= width) return text;
  let cut = text.length;
  while (cut > 1 && ctx.measureText(`${text.slice(0, cut)}…`).width > width) cut -= 1;
  return `${text.slice(0, cut)}…`;
}

/** The node's summary line: drawn on the canvas, never saved with the workflow. Made on
 * first use; null where the node cannot take one. */
export function summaryWidget(node) {
  const existing = node.widgets?.find((w) => w.name === SUMMARY_WIDGET);
  if (existing || typeof node.addCustomWidget !== "function") return existing || null;
  const widget = {
    name: SUMMARY_WIDGET,
    type: SUMMARY_WIDGET,
    value: "",
    warn: false,
    serialize: false,
    options: { serialize: false },
    computeSize: (width) => [width, 22],
    draw(ctx, _node, width, y, height) {
      if (!this.value) return;
      ctx.save();
      ctx.font = "12px sans-serif";
      ctx.fillStyle = this.warn ? SUMMARY_WARN_COLOR : SUMMARY_COLOR;
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillText(fitText(ctx, this.value, width - 30), 15, y + height / 2);
      ctx.restore();
    },
  };
  node.addCustomWidget(widget);
  return widget;
}

/** Show what a run found under the node's settings; an empty text clears the line. A
 * node that never had a line gets none for an empty text. */
export function showSummary(node, text, warn = false) {
  const has = node.widgets?.some((w) => w.name === SUMMARY_WIDGET);
  if (!text && !has) return;
  const widget = summaryWidget(node);
  if (!widget) return;
  const grew = !has;
  Object.assign(widget, { value: text || "", warn: Boolean(text && warn) });
  // Room for the new line, without undoing a size the user chose.
  if (grew && node.computeSize && node.setSize) {
    const need = node.computeSize();
    node.setSize([Math.max(node.size[0], need[0]), Math.max(node.size[1], need[1])]);
  }
  node.setDirtyCanvas?.(true, true);
}

/** Where a fixed layer goes to lie over ``box`` (a getBoundingClientRect), as the
 * properties boorulab.css places it by: whole pixels, so the layer does not shimmer as
 * the tab is resized. */
export function placeOver(box) {
  const px = (n) => `${Math.round(n)}px`;
  return { "--boorulab-layer-left": px(box.left), "--boorulab-layer-top": px(box.top),
    "--boorulab-layer-width": px(box.width), "--boorulab-layer-height": px(box.height) };
}
