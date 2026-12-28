/* global LiteGraph -- ComfyUI's page provides it */
// BooruLab in ComfyUI's page: the app in a sidebar tab, a search sent from it into a
// Posts node ("Use in workflow"), a post dragged from it onto the canvas, tag suggestions
// in the nodes' search fields, BooruLab's jobs in the bottom panel, "Check tags" on a
// selected prompt, the settings, the nodes' notices as toasts, and the site's tags put
// into custom-scripts' autocomplete. Everything goes through this pack's own routes
// (/boorulab/...), which hold BooruLab's token; the page never sees it.
//
// What needs no page is in boorulab_look.js (the nodes' colours and summary line),
// boorulab_text.js (words, checked terms, jobs) and boorulab_keys.js (a Mac's Option
// key), where the tests reach it; how it all looks is in boorulab.css.

import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { altKey, passOptionB } from "./boorulab_keys.js";
import { NODE_ROLES, applyLook, placeOver, showSummary } from "./boorulab_look.js";
import { isActive, isPrompt, jobView, problemLine, promptWord, replaceWord, searchWord } from "./boorulab_text.js";

document.head.append(Object.assign(document.createElement("link"), {
  rel: "stylesheet", href: new URL("./boorulab.css", import.meta.url).href }));

/** An element of a class, with its text. */
const el = (tag, className, textContent = "") => Object.assign(document.createElement(tag), { className, textContent });

const NODES = { posts: "BooruLabPosts", site: "BooruLabSiteSearch", images: "BooruLabLoadImages",
  videos: "BooruLabLoadVideos", save: "BooruLabSaveCollection" };
/** Which node loads a post, by its media. */
const LOADERS = { image: NODES.images, animation: NODES.videos, video: NODES.videos };
const LIVE = "live:";

/** BooruLab's address once the sidebar has connected, and its frame. */
const shown = { origin: null, frame: null };
/** A post being dragged out of the sidebar: what it is, and the label following it. */
let dragged = null;

async function request(path, body) {
  const response = await api.fetchApi(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.message || `BooruLab answered ${response.status}`);
  return data;
}

function toast(severity, detail, summary = "BooruLab") {
  app.extensionManager.toast.add({ severity, summary, detail, life: severity === "info" || severity === "success" ? 4000 : 9000 });
}

// What a node had to say: posts left out, nothing found.
api.addEventListener("boorulab.notice", ({ detail }) => toast(detail.severity || "info", detail.message));

// ------------------------------------------------------------------------- the graph

function canvasPoint(clientX, clientY) {
  const canvas = app.canvas;
  const rect = canvas.canvas.getBoundingClientRect();
  return [(clientX - rect.left) / canvas.ds.scale - canvas.ds.offset[0],
    (clientY - rect.top) / canvas.ds.scale - canvas.ds.offset[1]];
}

function canvasCentre() {
  const rect = app.canvas.canvas.getBoundingClientRect();
  return canvasPoint(rect.left + rect.width / 2 - 150, rect.top + rect.height / 2 - 100);
}

function addNode(type, at) {
  const node = LiteGraph.createNode(type);
  node.pos = [...at];
  app.graph.add(node);
  return node;
}

function setWidget(node, name, value) {
  const widget = node.widgets?.find((w) => w.name === name);
  if (widget) {
    widget.value = value;
    widget.callback?.(value);
  }
}

/** A search into the selected Posts node (or Site Search, for a live one), or a new one. */
function useSearch(db, text, at = null) {
  const live = db.startsWith(LIVE);
  const type = live ? NODES.site : NODES.posts;
  const selected = Object.values(app.canvas.selected_nodes || {});
  let node = at ? null : selected.find((n) => n.comfyClass === type);
  const made = !node;
  if (!node) node = addNode(type, at || canvasCentre());
  setWidget(node, live ? "site" : "database", live ? db.slice(LIVE.length) : db);
  setWidget(node, "search", text);
  setWidget(node, "follow_app", false);
  app.graph.setDirtyCanvas(true, true);
  return { node, made };
}

/** A post dropped on the canvas: a node selecting it, with the node that loads its
 * media after it -- Load Images for a picture, Load Videos for a video or animation. */
function dropPost(post, at) {
  const { node } = useSearch(post.db, `id:${post.id}`, at);
  setWidget(node, "count", 1);
  const loader = LOADERS[post.media ?? "image"];
  if (loader) node.connect(0, addNode(loader, [at[0] + node.size[0] + 40, at[1]]), 0);
  else toast("warn", `Post ${post.id} is ${post.media}, which nothing in ComfyUI loads.`);
  app.graph.setDirtyCanvas(true, true);
}

window.addEventListener("message", (event) => {
  if (!shown.origin || event.origin !== shown.origin || event.source !== shown.frame?.contentWindow) return;
  const message = event.data;
  if (message?.source !== "boorulab") return;
  if (message.type === "use") {
    const { node, made } = useSearch(message.db, message.text);
    toast("success", made ? `A new ${node.title} node has the search.` : `${node.title} has the search now.`);
  } else if (message.type === "saved") {
    listsStale();
  } else if (message.type === "hide") {
    // The keyboard comes back to this page: the same key, pressed again, is heard here.
    shown.frame.blur();
    window.focus();
    app.extensionManager.command.execute("BooruLab.ToggleSidebar");
  } else if (message.type.startsWith("drag-")) {
    dragStep(message);
  }
});

// The app reports a drag in its own frame's coordinates (it keeps the pointer while
// the button is down, wherever it goes); here they are the page's.
function pagePoint({ x, y }) {
  const rect = shown.frame.getBoundingClientRect();
  return [rect.left + x, rect.top + y];
}

/** Whether a point of the page is on the canvas itself, not a panel over it. */
function overCanvas(x, y) {
  const top = document.elementsFromPoint(x, y).find((el) => getComputedStyle(el).pointerEvents !== "none");
  return top === app.canvas?.canvas;
}

function dragStep(message) {
  if (message.type === "drag-start") {
    const label = el("div", "boorulab-drag", `Post ${message.post.id}`);
    document.body.append(label);
    dragged = { post: message.post, label };
  }
  if (!dragged) return;
  const [x, y] = pagePoint(message);
  const onCanvas = overCanvas(x, y);
  if (message.type === "drag-move" || message.type === "drag-start") {
    dragged.label.style.left = `${x + 14}px`;
    dragged.label.style.top = `${y + 10}px`;
    const kind = dragged.post.media && dragged.post.media !== "image" ? ` (${dragged.post.media})` : "";
    dragged.label.textContent = `Post ${dragged.post.id}${kind}${onCanvas ? " → drop to add it" : ""}`;
    dragged.label.classList.toggle("can-drop", onCanvas);
    return;
  }
  dragged.label.remove();
  if (message.type === "drag-end" && onCanvas) dropPost(dragged.post, canvasPoint(x, y));
  dragged = null;
}

// A press in ComfyUI's page (on the sidebar's edge, say) keeps going there while held:
// the app's frame would otherwise take the pointer as it passes over it.
document.addEventListener("pointerdown", () => {
  if (shown.frame) shown.frame.style.pointerEvents = "none";
}, true);
for (const type of ["pointerup", "pointercancel", "blur"]) {
  window.addEventListener(type, () => { if (shown.frame) shown.frame.style.pointerEvents = ""; }, true);
}

// ----------------------------------------------------------------------- the sidebar

// ComfyUI empties a sidebar tab when it is closed and draws it again when opened, and a
// frame taken out of the page loads again from the start. So the app's frame is never
// in the tab: it stays in a layer of its own over the page, laid over the tab while the
// tab shows and hidden while it does not. Closing the tab then loses nothing -- the
// search, the page, the scroll are as they were.
const layer = { holder: null, panel: null, following: false, place: "" };

function sidebarLayer() {
  if (!layer.holder) {
    layer.holder = el("div", "boorulab-layer");
    layer.holder.hidden = true;
    document.body.append(layer.holder);
  }
  return layer.holder;
}

/** Keep the layer over the tab, each frame while the tab shows; hide it once it is gone. */
function followPanel() {
  const { holder, panel } = layer;
  const box = panel?.isConnected ? panel.getBoundingClientRect() : null;
  if (!box || !box.width || !box.height) {
    holder.hidden = true;
    layer.following = false;
    return;
  }
  const place = placeOver(box);
  const key = Object.values(place).join(" ");
  if (layer.place !== key) {
    layer.place = key;
    for (const [name, value] of Object.entries(place)) holder.style.setProperty(name, value);
  }
  holder.hidden = false;
  requestAnimationFrame(followPanel);
}

function renderSidebar(panel) {
  panel.classList.add("boorulab-sidebar");
  const holder = sidebarLayer();
  layer.panel = panel;
  if (!layer.following) {
    layer.following = true;
    requestAnimationFrame(followPanel);
  }
  if (shown.frame) return; // the app is there already, as it was left
  const note = el("div", "boorulab-note");
  holder.replaceChildren(note);
  const connect = () => {
    note.className = "boorulab-note";
    note.replaceChildren(el("span", "boorulab-spinner"), el("span", "", "Starting BooruLab…"));
    request("/boorulab/connect", { origin: location.origin }).then(({ url }) => {
      const frame = document.createElement("iframe");
      frame.title = "BooruLab";
      frame.src = `${url}?embed=${encodeURIComponent(location.origin)}`;
      shown.origin = new URL(url).origin;
      shown.frame = frame;
      holder.replaceChildren(frame);
    }).catch((err) => offer(note, "Try again", connect, `BooruLab could not start: ${err.message}`));
  };
  connect();
}

/** Say in the tab's note why the app isn't there (text and elements), with a button for what can be done. */
function offer(note, label, act, ...why) {
  const button = el("button", "boorulab-button", label);
  button.type = "button";
  button.addEventListener("click", act);
  const said = el("span", "");
  said.append(...why);
  note.className = "boorulab-note is-error";
  note.replaceChildren(said, button);
}

// Started with --offline, ComfyUI tells the browser to show nothing from another address in its
// page, and BooruLab's server is one. The frame then stays empty, and only this event says so.
document.addEventListener("securitypolicyviolation", ({ effectiveDirective, blockedURI, disposition }) => {
  // The address may come with its path or without; "report" is a policy that only watches.
  if (effectiveDirective !== "frame-src" || disposition === "report" || !`${blockedURI}/`.startsWith(`${shown.origin}/`)) return;
  const note = document.createElement("div");
  offer(note, "Open BooruLab in a browser tab", openInTab, "ComfyUI was started with ", el("code", "", "--offline"),
    " (or ", el("code", "", "--disable-api-nodes"), ", its older name), which keeps its page from showing BooruLab inside it.");
  layer.holder.replaceChildren(note);
});

/** The app in a browser tab of its own. The tab opens at once, since browsers block one opened
 * after a wait, and BooruLab may have to start first: unused for a while, it stops. ComfyUI's
 * desktop app (either kind) hands what a page opens to the browser, so there the address comes first. */
function openInTab() {
  const tab = window.electronAPI || window.__comfyDesktop2 ? null : window.open("", "_blank");
  if (tab) tab.document.body.append("Starting BooruLab…");
  else toast("info", "Opening BooruLab in your browser…");
  request("/boorulab/connect", { origin: location.origin }).then(({ url }) => {
    if (tab) tab.location.replace(url);
    else window.open(url, "_blank");
  }, (err) => {
    tab?.close();
    toast("error", `BooruLab could not start: ${err.message}`);
  });
}

/** Load the app in the sidebar again from the start: for a server that was restarted. */
function reloadSidebar() {
  shown.frame = null;
  layer.holder?.replaceChildren();
  if (layer.panel?.isConnected) renderSidebar(layer.panel);
}

// ------------------------------------------------------------- folders just made

/** Read ComfyUI's lists again, soon: the app in the sidebar saved something, perhaps
 * into ComfyUI's input, where Load Image-Text lists folders. Several saves ending
 * together read them once. */
let staleTimer = null;
function listsStale() {
  clearTimeout(staleTimer);
  staleTimer = setTimeout(() => app.refreshComboInNodes?.()?.catch?.(() => {}), 500);
}

/** Folders a save has made that the page's lists have been read again for. */
const listedFolders = new Set();

/** After Save a Collection: ComfyUI reads its input folders when the page loads, so a
 * folder made since is in no node's list. Read the lists again, once per new folder. */
function folderSaved(node) {
  const folder = node.widgets?.find((w) => w.name === "folder")?.value;
  if (!folder || listedFolders.has(folder)) return;
  listedFolders.add(folder);
  const lists = (app.graph?._nodes || []).flatMap((n) => n.widgets || [])
    .filter((w) => w.type === "combo" && w.name === "folder" && Array.isArray(w.options?.values));
  if (lists.length && lists.every((w) => w.options.values.includes(folder))) return;
  app.refreshComboInNodes?.()?.catch?.(() => listedFolders.delete(folder));
}

// ---------------------------------------------------------------- tag suggestions

/** BooruLab's search fields, and the widget saying whose tags to suggest. */
const SEARCHES = { BooruLabPosts: "database", BooruLabAssociatedTags: "database", BooruLabSiteSearch: "site" };
/** What other extensions' suggestion lists look like. None marks the box it serves, so
 * one is noticed when it shows beside a box. */
const OTHER_LISTS = '.pysssss-autocomplete, [class*="autocomplete" i], [class*="suggestion" i], [role="listbox"]';

const setting = (id) => app.ui.settings.getSettingValue(id);

function widgetOf(box) {
  for (const node of app.canvas?.graph?._nodes || app.graph?._nodes || []) {
    const widget = node.widgets?.find((w) => w.element === box);
    if (widget) return { node, widget };
  }
  return null;
}

/** Another extension's list showing beside ``box`` now. */
function otherListBeside(box, ours) {
  const near = box.getBoundingClientRect();
  return [...document.querySelectorAll(OTHER_LISTS)].some((el) => {
    if (el === ours || ours?.contains(el) || el.closest(".boorulab-suggestions")) return false;
    // Such lists are often fixed in place, which leaves them no offsetParent: by size.
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden" &&
      r.left < near.right + 300 && r.right > near.left - 300 &&
      r.top < near.bottom + 300 && r.bottom > near.top - 300;
  });
}

/** BooruLab's search fields: a whitespace term (after - or ~), from the node's
 * database or site; always on, and its keys come first. */
function searchField(node, from) {
  return {
    mode: () => "own",
    word: searchWord,
    source() {
      const value = node.widgets.find((w) => w.name === from)?.value;
      return value && value !== "Loading..." ? `${from === "site" ? "site" : "db"}=${encodeURIComponent(value)}` : null;
    },
    written: (item, prefix) => `${prefix}${item.name} `,
    // The line under the node told of the search as it was run.
    typed: () => showSummary(node, ""),
  };
}

/** Another node's prompt box: a comma-separated tag, written as a prompt is, from the
 * database in the settings; on only as the settings say. */
function promptBox(node, widget) {
  return {
    mode() {
      const mode = setting("BooruLab.PromptSuggestions") || "off";
      if (mode === "off") return null;
      if ((setting("BooruLab.PromptBoxes") || "prompt") === "prompt" && !isPrompt(node, widget)) return null;
      return mode;
    },
    word: promptWord,
    // Written as a prompt is, in the prompt syntax: BooruLab escapes it.
    source: () => `db=${encodeURIComponent(setting("BooruLab.Database") || "")}` +
      `&syntax=${encodeURIComponent(setting("BooruLab.PromptSyntax") || "comfyui")}`,
    written: (item) => `${item.prompt ?? item.name}, `,
  };
}

/** Tags suggested in a text box as you type, from BooruLab's databases. Where another
 * extension suggests in the same box, BooruLab's list keeps out of its way: it shows
 * above the box, and answers Alt+Up, Alt+Down and Alt+Enter only -- or, set so, does
 * not show at all. */
function suggest(input, kind) {
  input.dataset.boorulabSuggests = "1";
  let list = null;
  let items = [];
  let active = 0;
  let asked = 0;
  let timer = 0;
  let mode = null;
  const beside = () => input.dataset.boorulabBeside === "1";

  const close = () => { list?.remove(); list = null; items = []; };
  const accept = (item) => {
    const word = kind.word(input.value, input.selectionStart);
    const next = replaceWord(input.value, input.selectionStart, word, kind.written(item, word.prefix));
    input.value = next.value;
    input.setSelectionRange(next.caret, next.caret);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    close();
  };
  const draw = () => {
    if (!items.length) { close(); return; }
    if (!list) {
      list = el("div", "boorulab-suggestions");
      document.body.append(list);
    }
    const rows = items.map((item, i) => {
      const row = el("div", `boorulab-suggestion${i === active ? " is-active" : ""}`);
      // The category is the row's dot, and its name the row's tooltip.
      row.dataset.cat = item.category || "other";
      row.title = item.category || "";
      row.append(el("span", "boorulab-suggestion-name", item.name), el("span", "boorulab-suggestion-count",
        item.stands_for ? `→ ${item.stands_for}` : (item.post_count ?? 0).toLocaleString()));
      row.addEventListener("pointerdown", (event) => { event.preventDefault(); accept(item); });
      return row;
    });
    if (beside()) rows.push(el("div", "boorulab-hint", `BooruLab: ${altKey("↓")} ↑ to choose, ${altKey("Enter")} to take`));
    list.replaceChildren(...rows);
    rows[active]?.scrollIntoView?.({ block: "nearest" });
    // Beside another extension's list, above the box: that one shows below it.
    const rect = input.getBoundingClientRect();
    list.style.left = `${rect.left}px`;
    list.style.top = beside() ? "" : `${rect.bottom + 2}px`;
    list.style.bottom = beside() ? `${innerHeight - rect.top + 2}px` : "";
  };
  const ask = async () => {
    mode = kind.mode();
    if (!mode) { close(); return; }
    if (mode !== "own" && otherListBeside(input, list)) input.dataset.boorulabBeside = "1";
    if (mode === "alone" && beside()) { close(); return; }
    const { needle } = kind.word(input.value, input.selectionStart);
    const source = kind.source();
    if (needle.length < 2 || needle.includes(":") || !source) { close(); return; }
    const mine = ++asked;
    let found;
    try {
      found = await request(`/boorulab/suggest?${source}&q=${encodeURIComponent(needle)}`);
    } catch {
      return;
    }
    if (mine !== asked || document.activeElement !== input) return;
    items = found;
    active = 0;
    draw();
  };
  input.addEventListener("input", () => { kind.typed?.(); clearTimeout(timer); timer = setTimeout(ask, 180); });
  input.addEventListener("keydown", (event) => {
    if (!list) return;
    // Beside another list, BooruLab's answers Alt keys only: the plain ones are the other's.
    if (beside() && mode !== "own" && !event.altKey && event.key !== "Escape") return;
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step) active = (active + step + items.length) % items.length;
    else if (event.key === "Enter" || (event.key === "Tab" && !beside())) accept(items[active]);
    else if (event.key === "Escape") { close(); return; }
    else return;
    event.preventDefault();
    // In BooruLab's own fields its list comes first; elsewhere it shares the box.
    if (mode === "own") event.stopImmediatePropagation();
    else event.stopPropagation();
    if (list) draw();
  }, true);
  input.addEventListener("blur", () => setTimeout(close, 100));
}

// A box is looked at the first time it is used -- focused, pressed or typed in --
// whatever node made it, whenever.
function consider(event) {
  const box = event.target;
  if (!(box instanceof HTMLTextAreaElement) || box.dataset.boorulabSuggests) return;
  const found = widgetOf(box);
  if (!found) return;
  const from = SEARCHES[found.node.comfyClass];
  suggest(box, from && found.widget.name === "search" ? searchField(found.node, from) : promptBox(found.node, found.widget));
}
for (const type of ["focusin", "pointerdown", "keydown"]) document.addEventListener(type, consider, true);

// ------------------------------------------------------------------------ jobs panel

function renderJobs(panel) {
  panel.classList.add("boorulab-jobs");
  const list = document.createElement("div");
  panel.replaceChildren(list);
  const draw = async () => {
    let jobs;
    try { jobs = await request("/boorulab/call/jobs", {}); } catch (err) {
      list.replaceChildren(el("p", "boorulab-jobs-empty", err.message));
      setTimeout(again, 5000);
      return;
    }
    list.replaceChildren(...(jobs.length ? jobs.slice(0, 30).map(jobRow) : [el("p", "boorulab-jobs-empty",
      "No BooruLab jobs yet: saves, fetches and the files nodes load appear here.")]));
    setTimeout(again, jobs.some(isActive) ? 1500 : 5000);
  };
  const again = () => { if (panel.isConnected) draw(); }; // until ComfyUI closes the panel
  draw(); // not again(): when the panel opens on this tab, it is handed over before it is in the page
}

function jobRow(job) {
  const view = jobView(job);
  const row = el("div", "boorulab-job");
  row.dataset.state = job.state;
  const title = el("span", "boorulab-job-title", job.title);
  title.title = job.title;
  row.append(title, el("span", "boorulab-job-state", view.said));
  if (isActive(job)) {
    const cancel = el("button", "boorulab-button", "Cancel");
    cancel.type = "button";
    cancel.addEventListener("click", () => request("/boorulab/call/job_cancel", { id: job.id })
      .catch((err) => toast("error", err.message)));
    row.append(cancel);
  }
  if (view.detail) row.append(el("span", "boorulab-job-detail", view.detail));
  if (view.fraction !== null) {
    const bar = el("div", "boorulab-job-bar");
    bar.setAttribute("role", "progressbar");
    bar.setAttribute("aria-valuenow", String(Math.round(view.fraction * 100)));
    const done = document.createElement("span");
    done.style.width = `${view.fraction * 100}%`;
    bar.append(done);
    row.append(bar);
  }
  return row;
}

// ------------------------------------------------------------------------- the nodes

/** After a run, each node says under its settings what it found ("8 of 1,204 posts");
 * changing a setting clears the line, which would no longer be true. */
function watchRuns(nodeType, nodeData) {
  const proto = nodeType.prototype;
  const { onExecuted, onWidgetChanged } = proto;
  proto.onExecuted = function (message) {
    onExecuted?.apply(this, arguments);
    const said = message?.boorulab_summary;
    if (said) showSummary(this, said.join(" · "), (message.boorulab_warn || []).some(Boolean));
    if (nodeData.name === NODES.save) folderSaved(this);
  };
  proto.onWidgetChanged = function () {
    const result = onWidgetChanged?.apply(this, arguments);
    showSummary(this, "");
    return result;
  };
}

// ------------------------------------------------------------------------ check tags

const promptWidget = (node) => node?.widgets?.find((w) => w.type === "customtext" ||
  w.element instanceof HTMLTextAreaElement || (w.type === "text" && w.options?.multiline));

async function checkTags() {
  const node = Object.values(app.canvas.selected_nodes || {})[0];
  const widget = promptWidget(node);
  if (!widget || !String(widget.value || "").trim()) {
    toast("warn", "Select a node with a prompt to check.");
    return;
  }
  const db = app.ui.settings.getSettingValue("BooruLab.Database") || undefined;
  let checked;
  try {
    checked = await request("/boorulab/call/prompt_check", { db, text: widget.value,
      syntax: setting("BooruLab.PromptSyntax") || "comfyui" });
  } catch (err) {
    toast("error", err.message);
    return;
  }
  const problems = checked.terms.filter((t) => t.problem);
  if (!problems.length) {
    toast("success", `Every tag is known: ${checked.summary}`, "Check tags");
    return;
  }
  const fixable = checked.fixed && checked.fixed !== widget.value;
  const replace = await app.extensionManager.dialog.confirm({
    title: "Check tags", message: checked.summary, type: "default",
    itemList: problems.map(problemLine),
    hint: fixable ? "Replace the prompt: old names updated, brackets escaped, each unknown tag " +
      "swapped for the closest real one?" : undefined,
  });
  if (replace && fixable) {
    widget.value = checked.fixed;
    widget.callback?.(checked.fixed);
    app.graph.setDirtyCanvas(true, true);
    toast("success", "The prompt was corrected.", "Check tags");
  }
}

// ---------------------------------------------------------------------- autocomplete

async function installAutocomplete() {
  const state = await request("/boorulab/autocomplete").catch(() => ({ available: false }));
  if (!state.available) {
    toast("warn", "custom-scripts (pysssss) is not installed, so there is no autocomplete list to fill.");
    return;
  }
  const db = app.ui.settings.getSettingValue("BooruLab.Database") || "";
  const go = await app.extensionManager.dialog.confirm({
    title: "Tags for autocomplete",
    message: `Put ${db || "BooruLab's default database"}'s tags into custom-scripts' autocomplete list?`,
    hint: state.backup ? "Its own list is already kept aside; \"Put custom-scripts' own autocomplete list back\" restores it."
      : "Its own list is kept aside first; \"Put custom-scripts' own autocomplete list back\" restores it.",
  });
  if (!go) return;
  toast("info", "Writing the tags…");
  try {
    await request("/boorulab/autocomplete", { action: "install", db: db || undefined });
    toast("success", "Done: reload the page for custom-scripts to read the new list.");
  } catch (err) {
    toast("error", err.message);
  }
}

async function restoreAutocomplete() {
  try {
    await request("/boorulab/autocomplete", { action: "restore" });
    toast("success", "custom-scripts' own list is back: reload the page for it to read it.");
  } catch (err) {
    toast("warn", err.message);
  }
}

// ------------------------------------------------------------------------- settings

const saveSetting = (key) => (value, previous) => {
  if (previous === undefined) return; // called as the setting loads: nothing changed
  request("/boorulab/settings", { [key]: value }).catch((err) => toast("error", err.message));
};

// Before ComfyUI's own listener, which looks for the Alt+B of `keybindings` below.
window.addEventListener("keydown", passOptionB, true);

app.registerExtension({
  name: "BooruLab",
  settings: [
    { id: "BooruLab.Python", name: "Python with BooruLab installed", category: ["BooruLab", "Server", "Python"],
      type: "text", defaultValue: "", tooltip: "Started when no BooruLab server is running. Empty: boorulab on the PATH " +
        "(pipx or uv install it there), or this ComfyUI's own Python if BooruLab is installed in it.",
      onChange: saveSetting("python") },
    { id: "BooruLab.Address", name: "Use the server at", category: ["BooruLab", "Server", "Address"],
      type: "text", defaultValue: "", tooltip: "A BooruLab server you started yourself, such as http://127.0.0.1:8621/. " +
        "Empty: one already running is found, or one is started.", onChange: saveSetting("url") },
    { id: "BooruLab.IdleMinutes", name: "Stop a server ComfyUI started after this many idle minutes",
      category: ["BooruLab", "Server", "Idle"], type: "number", defaultValue: 30, attrs: { min: 1, max: 1440 },
      onChange: saveSetting("idle_minutes") },
    { id: "BooruLab.Database", name: "Database for tag suggestions, Check tags and autocomplete", category: ["BooruLab", "Tags", "Database"],
      type: "text", defaultValue: "", tooltip: "A database's name in BooruLab. Empty: its default database." },
    { id: "BooruLab.PromptSuggestions", name: "Tag suggestions in other nodes' text boxes", category: ["BooruLab", "Tags", "Suggestions"],
      type: "combo", defaultValue: "off", options: [
        { value: "off", text: "Off" },
        { value: "alone", text: "Only where nothing else suggests" },
        { value: "alongside", text: `Alongside other suggestions (${altKey("↓")} ↑, ${altKey("Enter")})` }],
      tooltip: "BooruLab's own nodes always suggest tags in their search. Elsewhere: off, or where no other extension " +
        "shows a list beside the box, or alongside one -- then BooruLab's shows above the box and answers Alt keys only." },
    { id: "BooruLab.PromptBoxes", name: "Which text boxes", category: ["BooruLab", "Tags", "Boxes"],
      type: "combo", defaultValue: "prompt", options: [
        { value: "prompt", text: "Prompt boxes" },
        { value: "all", text: "Every multi-line text box" }],
      tooltip: "Prompt boxes: in nodes that give a conditioning (CLIP Text Encode and the like), or named prompt or text." },
    { id: "BooruLab.PromptSyntax", name: "Prompt syntax", category: ["BooruLab", "Tags", "Syntax"],
      type: "combo", defaultValue: "comfyui", options: ["comfyui", "a1111", "prompt_control"],
      tooltip: "How a suggested tag is written into a prompt, and how Check tags reads one: ComfyUI escapes ( ); " +
        "A1111 ( ) [ ]; Prompt Control also \\ : | < > #." },
    { id: "BooruLab.NodeColours", name: "Colour BooruLab's nodes by what they do", category: ["BooruLab", "Look", "Colours"],
      type: "boolean", defaultValue: true, tooltip: "New nodes: blue finds posts, green loads their files, purple works " +
        "with tags and prompts, cyan saves. A node keeps a colour you give it; off leaves new nodes in your theme's colour." },
  ],
  commands: [
    { id: "BooruLab.ToggleSidebar", label: "Show or hide BooruLab", icon: "pi pi-images",
      function: () => app.extensionManager.command.execute("Workspace.ToggleSidebarTab.boorulab") },
    { id: "BooruLab.ReloadSidebar", label: "Load BooruLab in the sidebar again", icon: "pi pi-refresh",
      tooltip: "The sidebar keeps the app as you left it; this starts it afresh, after its server was restarted",
      function: reloadSidebar },
    { id: "BooruLab.AddPosts", label: "Add a Posts node", icon: "pi pi-plus",
      function: () => addNode(NODES.posts, canvasCentre()) },
    { id: "BooruLab.CheckTags", label: "Check tags", icon: "pi pi-check-square",
      tooltip: "Check this prompt against the site's tags: unknown ones, old names, brackets to escape",
      function: checkTags },
    { id: "BooruLab.InstallAutocomplete", label: "Put BooruLab's tags into autocomplete (custom-scripts)",
      function: installAutocomplete },
    { id: "BooruLab.RestoreAutocomplete", label: "Put custom-scripts' own autocomplete list back",
      function: restoreAutocomplete },
  ],
  keybindings: [{ combo: { key: "b", alt: true }, commandId: "BooruLab.ToggleSidebar" }],
  menuCommands: [{ path: ["Extensions", "BooruLab"], commands: ["BooruLab.ToggleSidebar",
    "BooruLab.ReloadSidebar", "BooruLab.AddPosts", "BooruLab.InstallAutocomplete", "BooruLab.RestoreAutocomplete"] }],
  bottomPanelTabs: [{ id: "boorulab-jobs", title: "BooruLab", type: "custom", render: renderJobs }],
  getSelectionToolboxCommands: (item) => (promptWidget(item) ? ["BooruLab.CheckTags"] : []),

  beforeRegisterNodeDef(nodeType, nodeData) {
    if (NODE_ROLES[nodeData.name]) watchRuns(nodeType, nodeData);
  },
  nodeCreated(node) {
    // A setting never read yet is undefined: on, as its default is.
    if (setting("BooruLab.NodeColours") !== false) applyLook(node);
  },

  setup() {
    app.extensionManager.registerSidebarTab({
      id: "boorulab", icon: "pi pi-images", title: "BooruLab", label: "BooruLab",
      tooltip: `BooruLab: search, then Use in workflow or drag a post onto the canvas (${altKey("B")})`,
      type: "custom", render: renderSidebar,
    });
  },
});
