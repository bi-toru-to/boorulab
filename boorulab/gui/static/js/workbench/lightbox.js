// An enlarged post over the page. The picture fits the window at first; the corner
// buttons zoom in steps (the percentage is of the original image), scroll bars appear
// when it is larger than the window, and a click switches between fitting and the
// original size -- the cursor's magnifier says which. Videos and animations play.
//
// What is fetched is a setting: the thumbnail scaled up (nothing more), the site's
// sample size, or the original file. Zooming a sample past its own pixels fetches
// the original.

import { keyOf, referrerOf } from "./rows.js";
import { h, num, fill } from "../core/dom.js";
import { openDialog } from "../core/dialog.js";
import { eventKey, slotOf } from "../core/keymap.js";
import { loadingBar, setLoading, postFacts, postTags } from "./panels.js";

import { t } from "../core/i18n.js";
const STEPS = [0.1, 0.25, 0.33, 0.5, 0.67, 0.75, 1, 1.5, 2, 3, 4, 6, 8];

/** What to show for a post, by the setting and what the site allows. */
function source(post, how) {
  const playable = post.media === "video" || post.media === "animation";
  if (!post.embeddable || how === "thumbnail" || post.media === "flash" || !post.file) {
    return { url: post.thumbnail, kind: "img", poster: playable && post.embeddable && post.file && post.media !== "flash" };
  }
  if (post.media === "video") return { url: post.file, kind: "video" };
  if (post.media === "animation") return { url: post.file, kind: "img" };
  if (how === "original") return { url: post.file, kind: "img", full: true };
  // A site makes no sample of a small image: the original is then the fallback.
  return { url: post.sample || post.file, kind: "img", full: !post.sample,
    fallback: post.sample ? post.file : null };
}

function zoomer(frame, stage, label) {
  const state = { mode: "fit", scale: 1, media: null, width: 0, height: 0 };

  const fitScale = () => {
    if (!state.width) return 1;
    return Math.min((frame.clientWidth - 8) / state.width, (frame.clientHeight - 8) / state.height, 1);
  };
  const apply = (keep) => {
    const media = state.media;
    if (!media || !state.width) return;
    const scale = state.mode === "fit" ? fitScale() : state.scale;
    const before = keep && { x: (stage.scrollLeft + keep.x) / (media.offsetWidth || 1),
      y: (stage.scrollTop + keep.y) / (media.offsetHeight || 1) };
    media.style.setProperty("width", `${Math.round(state.width * scale)}px`);
    media.style.setProperty("height", `${Math.round(state.height * scale)}px`);
    stage.classList.toggle("is-fit", state.mode === "fit");
    label.textContent = `${Math.round(scale * 100)}%`;
    media.style.setProperty("cursor", state.mode === "fit" ? "zoom-in" : "zoom-out");
    if (before) {
      stage.scrollLeft = before.x * media.offsetWidth - keep.x;
      stage.scrollTop = before.y * media.offsetHeight - keep.y;
    }
    frame.dispatchEvent(new CustomEvent("zoomed", { detail: scale }));
  };
  const current = () => (state.mode === "fit" ? fitScale() : state.scale);
  const zoomTo = (scale, keep) => { state.mode = "zoom"; state.scale = scale; apply(keep); };
  const api = {
    state,
    set(media, width, height) {
      state.media = media;
      state.width = width;
      state.height = height;
      apply();
    },
    fit() { state.mode = "fit"; apply(); },
    original(keep) { zoomTo(1, keep); },
    zoomIn(keep) { zoomTo(STEPS.find((s) => s > current() + 0.001) ?? STEPS[STEPS.length - 1], keep); },
    zoomOut(keep) { zoomTo([...STEPS].reverse().find((s) => s < current() - 0.001) ?? STEPS[0], keep); },
    toggle(keep) {
      if (state.mode === "fit") zoomTo(fitScale() < 1 ? 1 : 2, keep);
      else api.fit();
    },
    current,
  };
  new ResizeObserver(() => apply()).observe(frame);
  return api;
}

/**
 * The results an enlarged post goes through, from the store's `key`: the page's, more pages
 * included, while they are the ones it was opened over. A search can replace them behind it, one
 * typed just before whose pause ran out, or a slow one that came in: from then on it goes on
 * through its own copy of them, with no more pages, since the page's are another search's. Going
 * on through the new results instead would jump from the post on screen to one it has no link to.
 * `now()` is what it goes through; `shown()` whether that is still what the page shows.
 * `null` if the post is not among them.
 */
export function resultsOf(store, key) {
  const revision = store.get("revision");
  const take = () => ({ posts: store.get("posts") || [], count: store.get("count"),
    hasMore: !!store.get("hasMore"), referrer: store.get("referrer"), db: store.get("db") });
  let held = take();
  if (!held.posts.some((p) => keyOf(p) === key)) return null;
  const shown = () => store.get("revision") === revision;
  return {
    shown,
    now() {
      if (shown()) held = take();
      else held.hasMore = false;
      return held;
    },
  };
}

export function openLightbox(app, id) {
  // By key (rows.js): several sites' posts can share an id.
  const results = resultsOf(app.store, id);
  if (!results) return;
  const posts = () => results.now().posts;
  let index = posts().findIndex((p) => keyOf(p) === id);
  const stage = h("div.lightbox-stage");
  const label = h("output.zoom-value", "100%");
  const frame = h("div.lightbox-frame", loadingBar(), stage);
  const zoom = zoomer(frame, stage, label);
  const button = (text, tip, kbd, run) => h("button.icon-button", { type: "button", "aria-label": tip,
    "data-tip": tip, "data-tip-kbd": kbd, onclick: run }, text);
  frame.append(h("div.zoom-controls", { role: "group", "aria-label": t("Zoom") },
    button("−", t("Zoom out"), app.keysFor("lightbox.zoom-out")[0], () => zoom.zoomOut()), label,
    button("+", t("Zoom in"), app.keysFor("lightbox.zoom-in")[0], () => zoom.zoomIn()),
    button("⤢", t("Fit the window"), app.keysFor("lightbox.fit")[0], () => zoom.fit()),
    button("1:1", t("Original size"), app.keysFor("lightbox.original")[0], () => zoom.original())));
  const note = h("p.lightbox-note.muted");
  const side = h("div.lightbox-side");
  const counter = h("span.muted");
  const prev = h("button.button", { type: "button", "aria-label": t("Previous post"),
    "data-tip-kbd": app.keysFor("lightbox.previous")[0] }, "‹");
  const next = h("button.button", { type: "button", "aria-label": t("Next post"),
    "data-tip-kbd": app.keysFor("lightbox.next")[0] }, "›");
  const layout = h("div.lightbox", h("div.lightbox-main", frame, note,
    h("div.lightbox-nav", prev, counter, next)), side);
  let seq = 0;
  let detail = null;

  // The row's own site's, where the search is over several: the page has none then,
  // and a site that wants its referrer refuses a file asked for without it.
  const referrer = () => referrerOf(posts()[index], results.now().referrer);
  const showMedia = (post, mine, chosen) => {
    const width = post.width || 0;
    const height = post.height || 0;
    setLoading(frame, true);
    let media;
    // A picture replaced by a larger one may still finish loading afterwards; only the
    // one on screen may drive the zoom, or the controls would size a picture no one sees.
    const onScreen = () => mine === seq && media.isConnected;
    if (chosen.kind === "video") {
      media = h("video.lightbox-media", { src: chosen.url, controls: true, loop: true, autoplay: true,
        muted: true, playsInline: true, poster: post.thumbnail || undefined });
      media.addEventListener("loadeddata", () => { if (onScreen()) setLoading(frame, false); });
      media.addEventListener("loadedmetadata", () => {
        if (onScreen() && !width) zoom.set(media, media.videoWidth, media.videoHeight);
      });
    } else {
      media = h("img.lightbox-media", { src: chosen.url || "", alt: t("Post id {id}", { id: post.id }), referrerpolicy: referrer(),
        draggable: "false" });
      media.addEventListener("load", () => {
        if (!onScreen()) return;
        setLoading(frame, false);
        zoom.set(media, width || media.naturalWidth, height || media.naturalHeight);
      });
      media.addEventListener("click", (event) => {
        const r = stage.getBoundingClientRect();
        zoom.toggle({ x: event.clientX - r.left, y: event.clientY - r.top });
      });
    }
    media.addEventListener("error", () => {
      if (!onScreen()) return;
      if (chosen.fallback) {
        const original = showMedia(post, mine, { url: chosen.fallback, kind: "img", full: true });
        original.dataset.full = "1";
        return;
      }
      setLoading(frame, false);
      note.textContent = t("The file could not be shown here. Open it on the site instead.");
    });
    fill(stage, media);
    zoom.set(media, width, height);
    if (chosen.poster) {
      note.textContent = "";
      stage.append(h("button.button.play", { type: "button", onclick: () => showMedia(post, mine, { url: post.file,
        kind: post.media === "video" ? "video" : "img" }) }, `▶ ${t("Play")}`));
    }
    return media;
  };

  // A sample zoomed past its own pixels: fetch the original once.
  frame.addEventListener("zoomed", (event) => {
    const media = zoom.state.media;
    if (!detail || !media || media.tagName !== "IMG" || media.dataset.full || !detail.file
      || !detail.embeddable || detail.media !== "image" || app.settings.enlarge_with === "thumbnail") return;
    if (media.naturalWidth && event.detail * zoom.state.width > media.naturalWidth * 1.05) {
      media.dataset.full = "1";
      setLoading(frame, true);
      const full = new Image();
      full.referrerPolicy = referrer();
      full.addEventListener("load", () => { media.src = full.src; setLoading(frame, false); });
      full.addEventListener("error", () => setLoading(frame, false));
      full.src = detail.file;
    }
  });

  const show = async () => {
    const row = posts()[index];
    if (!row) return;
    const mine = ++seq;
    detail = null;
    note.textContent = "";
    counter.textContent = t("{count} of {total}", { count: num(index + 1), total: num(results.now().count) });
    prev.disabled = index === 0;
    next.disabled = index >= posts().length - 1 && !results.now().hasMore;
    // Narrow, the two scroll as one: a post starts at its picture, wherever the last was left.
    layout.scrollTop = 0;
    zoom.fit();
    showMedia({ ...row, embeddable: false }, mine, { url: row.thumbnail, kind: "img" });
    fill(side, h("p.post-id", t("Post id {id}", { id: row.id })),
      h("dl.facts", postFacts(row).flatMap(([k, v]) => [h("dt", k), h("dd", v)])));
    try {
      const post = await app.memo("post", { db: row.db || results.now().db, id: row.id }, { channel: "lightbox", urgent: true });
      if (mine !== seq) return;
      detail = post;
      const chosen = source(post, app.settings.enlarge_with || "sample");
      if (chosen.url && chosen.url !== row.thumbnail) {
        // Keep the thumbnail on screen until the larger file has arrived.
        const media = showMedia(post, mine, chosen);
        if (chosen.full && media.tagName === "IMG") media.dataset.full = "1";
      } else {
        setLoading(frame, false);
        if (!post.embeddable) note.textContent = t("This site does not let other pages show its files, so the thumbnail is shown instead. Open it on the site for the full image.");
        else if (post.media === "flash") note.textContent = t("Flash cannot play here. Open it on the site.");
      }
      fill(side, h("p.post-id", t("Post id {id}", { id: post.id })),
        h("p", h("a", { href: post.page, target: "_blank", rel: "noopener noreferrer" }, t("Open on the site"))),
        h("dl.facts", postFacts(post).flatMap(([k, v]) => [h("dt", k), h("dd", v)])), postTags(app, post));
    } catch (err) {
      if (mine === seq && err.status !== 409) side.append(h("p.error", err.message));
    }
  };
  const step = async (delta) => {
    if (delta > 0 && index >= posts().length - 1 && results.now().hasMore) {
      await app.qc.loadPage(app.store.get("offset"));
    }
    index = Math.min(Math.max(0, index + delta), posts().length - 1);
    // The page's selection follows only while the page shows these results.
    if (results.shown()) app.store.set({ selected: keyOf(posts()[index]) ?? null });
    show();
  };
  prev.addEventListener("click", () => step(-1));
  next.addEventListener("click", () => step(1));
  stage.addEventListener("wheel", (event) => {
    if (!event.ctrlKey) return;
    event.preventDefault();
    const r = stage.getBoundingClientRect();
    const keep = { x: event.clientX - r.left, y: event.clientY - r.top };
    if (event.deltaY < 0) zoom.zoomIn(keep); else zoom.zoomOut(keep);
  }, { passive: false });
  // Its keys are commands of the "lightbox" scope (core.js): yours or an extension's
  // keys for them, and an extension's own commands of that scope, are read here.
  const actions = { previous: () => step(-1), next: () => step(1), "zoom-in": () => zoom.zoomIn(),
    "zoom-out": () => zoom.zoomOut(), fit: () => zoom.fit(), original: () => zoom.original() };
  const offAction = app.on("lightbox", (name) => actions[name]?.());
  const onKey = (event) => {
    if (event.defaultPrevented || event.target.closest?.("input, textarea")) return; // i18n: code
    const key = eventKey(event);
    const id = key && app.keymap().byKey.get(slotOf("lightbox", key))?.command;
    const command = id && app.command(id);
    if (!command?.run || (command.enabled && !command.enabled(app))) return;
    event.preventDefault();
    try { command.run(app); } catch (err) { console.error(err); }
  };
  document.addEventListener("keydown", onKey);
  // The outer box is what the layout measures (app.css): narrow, and the details go below.
  openDialog({ title: t("Post"), size: "full", body: h("div.lightbox-room", layout),
  onClose: () => { document.removeEventListener("keydown", onKey); offAction(); } });
  show();
}
