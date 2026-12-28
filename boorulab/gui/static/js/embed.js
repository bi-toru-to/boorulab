// The app inside ComfyUI: shown in its sidebar, in a frame opened as ?embed=<ComfyUI's
// origin>. "Use in workflow" sends the search there, where it fills a Posts node; a post
// dragged from the grid onto ComfyUI's canvas becomes one. Messages go only to that
// origin, and only a page the server was told of may frame the app at all.
// Wherever the app runs, it says what it searches now, for a Posts node following it.
//
// The drag is the app's own, not the browser's: browsers keep a drag that starts in a
// frame from another origin out of the page around it. A press inside the frame keeps
// the pointer's events here wherever it goes, so the app reports where it is, and
// ComfyUI draws the drag and takes the drop.

import { asKey, rowOf } from "./workbench/rows.js";
import { debounce } from "./core/dom.js";

import { t } from "./core/i18n.js";
const LOCAL = /^http:\/\/(127\.0\.0\.1|localhost|\[::1\]):\d{1,5}$/;
/** How far the pointer moves before a press on a post becomes a drag. */
const DRAG_FROM = 6;

/** ComfyUI's origin when the app is shown inside it; null otherwise. */
export function embedder() {
  if (window.parent === window) return null;
  const origin = new URLSearchParams(location.search).get("embed");
  return origin && LOCAL.test(origin) ? origin : null;
}

export function registerEmbedding(app) {
  const share = debounce(() => {
    const db = app.store.get("db");
    if (db) app.api.op("share_search", { db, text: app.store.get("text") || "" }).catch(() => {});
  }, 400);
  app.store.on("revision", share);

  const origin = embedder();
  app.embedded = !!origin;
  if (!origin) return;
  document.documentElement.classList.add("is-embedded");
  const send = (message) => window.parent.postMessage({ source: "boorulab", ...message }, origin);

  app.registerAction({ id: "use-in-workflow", label: t("Use in workflow"), order: 1, primary: true,
    enabled: (a) => !a.store.get("idle") && !a.qc?.multi,
    help: t("Put this search into ComfyUI: into the Posts node selected there, or a new one. " +
      "A post dragged onto the canvas becomes a node too."),
    run: (a) => send({ type: "use", db: a.store.get("db"), text: a.store.get("text") || "" }) });

  // ComfyUI's page hears no key pressed in here, its own for this sidebar included.
  const hide = () => send({ type: "hide" });
  app.registerCommand({ id: "view.comfyui-sidebar", label: t("Hide BooruLab in ComfyUI"), shortcut: "Alt+B",
    run: hide, overDialog: () => hide });

  dragPosts(app, send);

  // A save that ends here may have made a folder ComfyUI lists (one in its input): it
  // is told, and reads its folder lists again.
  const ended = savesEnding();
  app.store.on("jobs", (state) => {
    for (const folder of ended(state.jobs || [])) send({ type: "saved", folder });
  });
}

/** The folders of jobs that ended since the last call: called with every list of jobs,
 * it gives each save's folder once, and nothing for jobs that had ended before the
 * first call. */
export function savesEnding() {
  let over = null; // ids of jobs seen ended; null until the first list
  return (jobs) => {
    const ended = jobs.filter((j) => j.state === "done" || j.state === "cancelled");
    const fresh = over ? ended.filter((j) => j.folder && !over.has(j.id)) : [];
    over = new Set([...(over || []), ...ended.map((j) => j.id)]);
    return [...new Set(fresh.map((j) => j.folder))];
  };
}

function dragPosts(app, send) {
  let press = null;     // {post, x, y, id, target} from pointerdown until pointerup
  let dragging = false;
  let swallowClick = false;
  const at = (event) => ({ x: event.clientX, y: event.clientY });

  document.addEventListener("pointerdown", (event) => {
    const tile = event.button === 0 && event.target.closest?.(".tile");
    const post = tile && rowOf(app.store.get("posts"), asKey(tile.dataset.key));
    if (!post) return;
    press = { post: { db: post.db || app.store.get("db"), id: post.id, md5: post.md5, media: post.media },
      ...at(event),
      id: event.pointerId, target: event.target };
  });
  document.addEventListener("pointermove", (event) => {
    if (!press || event.pointerId !== press.id) return;
    if (!dragging) {
      if (Math.hypot(event.clientX - press.x, event.clientY - press.y) < DRAG_FROM) return;
      dragging = true;
      press.target.setPointerCapture?.(press.id);
      document.documentElement.classList.add("is-dragging-post");
      send({ type: "drag-start", post: press.post, ...at(event) });
    }
    send({ type: "drag-move", ...at(event) });
  });
  const end = (event, cancelled) => {
    if (!press || event.pointerId !== press.id) return;
    if (dragging) {
      send({ type: cancelled ? "drag-cancel" : "drag-end", ...at(event) });
      document.documentElement.classList.remove("is-dragging-post");
      swallowClick = true; // the press was a drag, not a click on the post
      setTimeout(() => { swallowClick = false; }, 0);
    }
    press = null;
    dragging = false;
  };
  document.addEventListener("pointerup", (event) => end(event, false));
  document.addEventListener("pointercancel", (event) => end(event, true));
  document.addEventListener("click", (event) => {
    if (swallowClick) { event.stopPropagation(); event.preventDefault(); }
  }, true);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && dragging) end({ pointerId: press.id, clientX: 0, clientY: 0 }, true);
  });
}
