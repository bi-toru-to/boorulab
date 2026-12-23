// Saving: where the files go and what they are called, the tag file beside each, what
// becomes of the images, how the files are fetched, and what a save writes about itself
// -- with the first few posts
// shown as they would be saved. The Save dialog has every choice; the Save panel keeps
// the everyday ones and opens the dialog for the rest. Both start from the last choices
// made (kept in settings), and the help on every option is the library's own
// description. A collection's options open in the same sections (saveSections).
// Each section shows its essentials; the rest is under "More", and anything particular
// to tag files is a step -- any op the library or an extension registered.

import { h, clear, num, bytes, fill, debounce } from "../core/dom.js";
import { openDialog } from "../core/dialog.js";
import { loadingBar, setLoading } from "./panels.js";
import { check, folderField, liveSummary, markInvalid, more, optionHelp, select } from "../core/form.js";
import { tagSection } from "./save_tags.js";
import { sitesLine } from "./sites.js";
import { handlersField, stagesSection } from "./save_steps.js";

import { N_, t, tn } from "../core/i18n.js";
/** How files are arranged under the chosen folder. */
export const FOLDER_LAYOUTS = [
  { id: "flat", label: N_("One folder"), subdir: "", tip: N_("Every file in the chosen folder.") },
  { id: "artist", label: N_("A folder per artist"), subdir: "{artist}", tip: N_("Named after each post's least-used artist tag.") },
  { id: "rating", label: N_("A folder per rating"), subdir: "{rating}", tip: "safe, questionable, explicit…" }, // i18n: code
  { id: "year", label: N_("A folder per year"), subdir: "{date:%Y}", tip: N_("The year each post was uploaded.") },
  { id: "type", label: N_("A folder per file type"), subdir: "{ext}", tip: "png, jpg, webm…" }, // i18n: code
];
export const FILE_NAMES = [
  { id: "id", label: N_("Post id"), filename: "{id}" },
  { id: "md5", label: "md5", filename: "{md5}" },
  { id: "artist_id", label: N_("Artist and id"), filename: "{artist}_{id}" },
];
const CUSTOM = "custom";
/** The template field last typed in, where "What a name can use" puts a click. */
let lastTemplate = null;

const DEFAULTS = { subdir: "", filename: "{id}", tag_files: false, skip_obtained: true, tag_options: {}, images: null,
  reports: {}, download: {}, stages: {} };
/** The downloader's own defaults, for the fields the dialog shows. */
const VARIANT = "original";
const CONCURRENCY = 32;
const MAX_CONCURRENCY = 256;
/** Bytes in a megabyte, as the library counts them (units.MB). */
const MB = 1_000_000;

/** Starting points; your own are kept beside them. */
export const SAVE_PRESETS = [
  { id: "files", label: N_("Files only"),
    options: { subdir: "", filename: "{id}", tag_files: false, tag_options: {}, images: null } },
  { id: "tagged", label: N_("Files with a tag file beside each"),
    options: { subdir: "", filename: "{id}", tag_files: true, tag_options: {}, images: null } },
  { id: "artist", label: N_("A folder per artist, with tag files"),
    options: { subdir: "{artist}", filename: "{artist}_{id}", tag_files: true, tag_options: {}, images: null } },
  { id: "comfyui", label: N_("Tagged images for ComfyUI"),
    options: { subdir: "", filename: "{id}", tag_files: true, tag_options: { escape: "comfyui", topical_only: true },
      images: { max_short_side: 1024, ext: ".png", delete_original: true } } },
];

const copy = (value) => JSON.parse(JSON.stringify(value));

function suggestedFolder(app) {
  const tag = (app.store.get("terms") || []).find((term) => term.kind === "tag");
  return `downloads/${tag ? tag.label.replace(/[^\w.-]+/g, "_") : "saved"}`; // i18n: code
}

/** The choices to start from: the last ones made, else the defaults. */
function startingOptions(app) {
  return { ...copy(DEFAULTS), ...copy(app.settings.save_options || {}) };
}

/** The choices without their folder, to keep in the settings. A copy: the dialog edits
 * its choices in place, and settings sharing them would change with every later edit. */
export function choicesToKeep(state) {
  const { dest, ...kept } = state;
  return copy(kept);
}

/** Keep the choices for next time, and the folder apart from them: presets carry no
 * folder, but the next save starts where the last one was pointed. */
const remember = debounce((app, state) => {
  const { dest } = state;
  const kept = choicesToKeep(state);
  const patch = {};
  if (JSON.stringify(kept) !== JSON.stringify(app.settings.save_options || {})) patch.save_options = kept;
  if (dest.trim() && dest.trim() !== app.settings.save_folder) patch.save_folder = dest.trim();
  if (Object.keys(patch).length) app.saveSettings(patch).catch(() => {});
}, 600);

/** Where a save starts: the folder last chosen, else one named after the search. */
const startingFolder = (app) => app.settings.save_folder || suggestedFolder(app);

/** Which posts a save takes while some are picked: those, or all the search found.
 * Two or more were picked on purpose, so they are what it starts on; a single one may
 * only have been clicked to look at, so then it starts on all. Null where there is
 * nothing to choose: none picked, or every post. */
export function postsToSave(picked, count, chosen = null) {
  if (!picked || !count || picked >= count) return null;
  return chosen ?? (picked > 1 ? "picked" : "all");
}

/** The choice between the picked posts and all of them, shown while there is one.
 * `names()` are the posts to save alone, else null; `changed` hears when they change. */
function postsChoice(app, changed) {
  const picked = () => app.qc?.pickedNames?.() ?? [];
  let chosen = null;
  let last = null;
  const button = (which) => h("button.segment", { type: "button", role: "radio",
    onclick: () => { chosen = which; refresh(); } });
  const buttons = { picked: button("picked"), all: button("all") };
  const label = t("Which posts");
  const el = h("section.save-section.which-posts");
  const which = () => postsToSave(picked().length, app.store.get("count"), chosen);
  const names = () => (which() === "picked" ? picked() : null);
  const refresh = () => {
    if (!postsToSave(picked().length, app.store.get("count"))) chosen = null;
    const now = which();
    el.hidden = !now;
    // Out of the page while there is no choice, so a dialog doesn't open on it.
    if (!now) clear(el);
    else if (!el.firstChild) {
      el.append(h("h3.section-title", label), h("div.segmented", { role: "radiogroup", "aria-label": label },
        buttons.picked, buttons.all));
    }
    buttons.picked.textContent = tn("The picked post", "The {n} picked posts", picked().length);
    buttons.all.textContent = tn("All {n} posts", "All {n} posts", app.store.get("count") ?? 0);
    for (const [key, b] of Object.entries(buttons)) b.setAttribute("aria-checked", String(key === now));
    const key = JSON.stringify(names());
    const same = last === null || key === last;
    last = key;
    if (!same) changed();
  };
  refresh();
  const off = app.store.on(["picked", "count", "posts"], refresh);
  return { el, names, count: () => names()?.length ?? app.store.get("count") ?? 0, destroy: off };
}

function saveArgs(app, state, only = null) {
  // From several sites: each picture once, as the grid shows it (sitesArgs).
  return { db: app.store.get("db"), query: app.store.get("query"), ...(app.qc?.sitesArgs || {}), dest: state.dest.trim(),
    ...(only ? { only_posts: only } : {}),
    subdir: state.subdir, filename: state.filename, tag_files: state.tag_files,
    skip_obtained: state.skip_obtained, tag_options: state.tag_options, images: state.images,
    ...(app.qc?.multi && state.tag_options_by_site ? { tag_options_by_site: state.tag_options_by_site } : {}),
    reports: state.reports || {}, download: state.download || {}, stages: state.stages || {} };
}

async function startSave(app, state, only) {
  const job = await app.api.op("save", saveArgs(app, state, only));
  app.toast(t("Saving into {folder}. Progress shows in Jobs.", { folder: state.dest }), "ok",
    { label: t("Open the folder"), run: () => app.api.op("reveal", { job: job.id }) });
  app.emit("job-started", job);
  return job;
}


/** The help on a CDN layout option, nested within the download options. */
function cdnHelp(app, field) {
  return app.catalog?.save_options?.download?.$defs?.CdnLayout?.properties?.[field]?.description || "";
}

/** The plan in words. ``saveAgain``, given, offers to take back the posts the folder's
 * record leaves out -- else a save of nothing new says only "0 posts". */
function planSummary(p, saveAgain = null) {
  const batch = p.batches[0] || {};
  const before = batch.already_obtained || 0;
  const again = before && saveAgain ? h("button.link-button", { type: "button", onclick: saveAgain,
    "data-tip": t("Also save the posts this folder's record says were saved into it before. Files still there are not fetched again.") },
  t("Save them again")) : null;
  return [
    p.posts === 0 && before
      ? h("p.plan-lede", tn("The {n} post was saved into this folder before.", "All {n} posts were saved into this folder before.",
        before), " ", again)
      : h("p.plan-lede", before
        ? tn("{n} post, up to {size}, leaving out {before} saved here before.", "{n} posts, up to {size}, leaving out {before} saved here before.",
          p.posts, { size: bytes(p.bytes), before: num(before) })
        : tn("{n} post, up to {size}.", "{n} posts, up to {size}.", p.posts, { size: bytes(p.bytes) }), " ", again),
    sitesLine(batch.sites),
    h("p.muted", t("Into "), h("code", p.output_dir)),
    h("ul.plain.steps", p.stages.map((s) => h("li", h("strong", s.label || s.name.replace(/_/g, " ")), ": ", s.summary))),
    p.diagnostics.map((d) => h(d.severity === "error" ? "p.error" : "p.warn", d.message)),
  ];
}

const ACTIONS = { resize: N_("resized"), convert: N_("converted"), reencode: N_("saved again"), keep: N_("kept as it is") };

/** What resizing would make of a post, in words. */
function imageLine(app, x, image) {
  if (image.action === "skip") return t("{type}: not a still image, saved as it is.", { type: x.ext });
  if (image.action === "handled") {
    const by = (app.catalog?.file_handlers || []).find((r) => r.name === image.handler);
    return t("{size} {type}: made by {handler}.", { size: `${x.width} × ${x.height}`, type: x.ext, handler: by?.label || image.handler });
  }
  return t("{from} → {to}, {what}.", { from: `${x.width} × ${x.height} ${x.ext}`, to: `${image.width} × ${image.height} ${image.ext}`,
    what: ACTIONS[image.action] ? t(ACTIONS[image.action]) : image.action });
}

function previewCards(app, p) {
  // By site and id: two sites' posts can share an id.
  const home = app.store.get("db");
  const key = (db, id) => `${db || home}:${id}`;
  const posts = new Map((app.store.get("posts") || []).map((x) => [key(x.db, x.id), x]));
  const slashes = (path) => (path || "").replace(/\\/g, "/");
  const base = slashes(p.output_dir).replace(/\/$/, "");
  const relative = (path) => (slashes(path).startsWith(`${base}/`) ? slashes(path).slice(base.length + 1) : path);
  return h("ul.plain.preview-cards", p.previews.map((x) => {
    const thumb = posts.get(key(x.db, x.id))?.thumbnail;
    const image = x.image;
    return h("li.preview-card",
      thumb ? h("img.preview-thumb", { src: thumb, alt: "", loading: "lazy" }) : h("div.preview-thumb.no-thumb"),
      h("div.preview-text",
        h("code.preview-path", { "data-tip": x.path }, relative(x.path)),
        x.tags != null ? h("p.preview-tags", { "data-tip": t("The tag file beside it") }, x.tags || t("(no tags left)")) : null,
        image ? h("p.muted", imageLine(app, x, image))
          : h("p.muted", `${x.width} × ${x.height} ${x.ext}, ${bytes(x.bytes)}`)));
  }));
}

// --------------------------------------------------------------------- the controls

/** A template choice: presets, or your own template typed in. */
function templateField(label, presets, key, state, changed, tip) {
  const current = presets.find((x) => x[key] === state[key]);
  const custom = h("input.input.template-input", { value: state[key], "aria-label": t("{field} template", { field: label }), spellcheck: false,
    hidden: !!current, placeholder: key === "subdir" ? "{artist}/{date:%Y}" : "{artist|slug}_{id}" });
  const choice = h("select.select", { "aria-label": label },
    presets.map((x) => h("option", { value: x.id, selected: x === current, "data-tip": x.tip && t(x.tip) }, t(x.label))),
    h("option", { value: CUSTOM, selected: !current }, t("Your own template…")));
  choice.addEventListener("change", () => {
    custom.hidden = choice.value !== CUSTOM;
    if (choice.value !== CUSTOM) state[key] = presets.find((x) => x.id === choice.value)[key];
    else custom.focus();
    changed();
  });
  custom.addEventListener("input", () => { state[key] = custom.value; changed(); });
  custom.addEventListener("focus", () => { lastTemplate = custom; });
  return h("div.field", h("label.field-label", { "data-tip": tip }, label), choice, custom);
}

/** What a name template may use: click one to put it where the cursor was. */
function templateHelp(app) {
  const insert = (text) => {
    const target = lastTemplate;
    if (!target?.isConnected || target.hidden) return;
    const at = target.selectionStart ?? target.value.length;
    target.value = target.value.slice(0, at) + text + target.value.slice(target.selectionEnd ?? at);
    target.dispatchEvent(new Event("input"));
    target.focus();
  };
  return h("details.template-help", h("summary", t("What a name can use")),
    h("p.field-help", t("Click to add it to the template you were typing in.")),
    h("div.token-list", (app.catalog?.attributes || []).map((a) => h("button.token", { type: "button",
      "data-tip": a.example ? t("{help} For example: {example}", { help: a.help, example: a.example }) : a.help, onclick: () => insert(`{${a.name}}`) }, a.name))),
    h("p.field-help", t("Then a filter: {artist|slug}, {id:07d}, {date:%Y-%m}.")),
    h("div.token-list", (app.catalog?.template_filters || []).map((f) => h("button.token", { type: "button",
      "data-tip": f.help, onclick: () => insert(`|${f.name}`) }, `|${f.name}`))));
}

function whereSection(app, state, changed, { compact }) {
  const folder = folderField(app, { label: t("Folder"), value: state.dest, placeholder: "downloads/forest" });
  folder.input.dataset.fieldPath = "dest";  // a folder that can't be written is refused for it
  folder.input.addEventListener("input", () => { state.dest = folder.input.value; changed(); });
  folder.input.closest(".field").querySelector(".field-label").dataset.tip = t("Where the files go. A relative folder is inside the database's folder.");
  return h("div.stack", folder.element,
    h("div.field-row",
      templateField(t("Layout"), FOLDER_LAYOUTS, "subdir", state, changed, t("How files are arranged in the folder.")),
      templateField(t("File names"), FILE_NAMES, "filename", state, changed, t("What each file is called. The extension is added for you."))),
    app.qc?.multi ? clashField(app, state, changed) : null,
    compact ? null : templateHelp(app));
}

const CLASH_SUFFIX = "_{database}";

/** Several sites: what a name two sites' files would share gets, before its extension. */
function clashField(app, state, changed) {
  const d = (state.download ||= {});
  const input = h("input.input.template-input", { value: d.clash_suffix ?? CLASH_SUFFIX, placeholder: CLASH_SUFFIX,
    spellcheck: false, "aria-label": t("When two sites' names meet, add"), dataset: { fieldPath: "download.clash_suffix" } });
  input.addEventListener("change", () => {
    const value = input.value.trim() || CLASH_SUFFIX;
    if (value === CLASH_SUFFIX) delete d.clash_suffix; else d.clash_suffix = value;
    changed();
  });
  return h("div.field", h("label.field-label", { "data-tip": optionHelp(app, "download", "clash_suffix") },
    t("When two sites' names meet, add")), input);
}

/** A name two sites' files share, as the ending set makes it: "3_e621.png". */
function clashExample(state, db, site) {
  const ending = (state.download?.clash_suffix ?? CLASH_SUFFIX).replaceAll("{database}", db).replaceAll("{site}", site);
  return `3${ending}.png`; // i18n: code (a file name)
}

function imageSection(app, state, changed) {
  const img = () => state.images;
  const set = (key, fallback) => (value) => {
    if (value === fallback) delete img()[key]; else img()[key] = value;
    draw();
    changed();
  };
  const body = h("div.stack.indent");
  const draw = () => {
    body.hidden = !img();
    if (!img()) { clear(body); return; }
    const i = img();
    const lossy = i.ext === ".jpg" || (i.ext === ".webp" && !i.webp_lossless);
    const size = h("input.input", { type: "number", min: 16, step: 16, value: i.max_short_side ?? "", placeholder: t("No resizing"),
      "aria-label": t("Shorter side at most") });
    size.addEventListener("change", () => set("max_short_side", null)(size.value ? Number(size.value) : null));
    const quality = h("input.range", { type: "range", min: 1, max: 100, value: i.quality ?? 90, "aria-label": t("Quality") });
    const qualityOut = h("output", String(i.quality ?? 90));
    quality.addEventListener("input", () => { qualityOut.textContent = quality.value; });
    quality.addEventListener("change", () => set("quality", 90)(Number(quality.value)));
    const replacing = !i.output_dir;
    fill(body,
      h("div.field-row",
        h("div.field", h("label.field-label", { "data-tip": optionHelp(app, "images", "max_short_side") }, t("Shorter side at most (px)")), size),
        select(t("Format"), [["same", t("Keep each file's")], [".png", "PNG"], [".jpg", "JPEG"], [".webp", t("WebP")]], i.ext ?? "same",
          set("ext", "same"), optionHelp(app, "images", "ext"))),
      lossy ? h("div.field", h("label.field-label", { "data-tip": optionHelp(app, "images", "quality") }, t("Quality")),
        h("span.slider", quality, qualityOut)) : null,
      select(t("The files as fetched"), [["replace", t("Replace them with the resized ones")],
        ["keep", t("Keep them, and put resized copies in a “resized” folder")]], replacing ? "replace" : "keep", (v) => {
        if (v === "replace") { delete i.output_dir; i.delete_original = true; } else { i.output_dir = "resized"; delete i.delete_original; }
        draw();
        changed();
      }, t("Replacing saves space. The folder's record still knows what was saved, so nothing is fetched twice.")),
      // Replacing moves each tag file with its image; only kept originals leave a choice.
      replacing ? null : select(t("Their tag files"), [["copy", t("Copied beside the resized ones")],
        ["move", t("Moved beside the resized ones")], ["leave", t("Left with the originals")]], i.sidecars ?? "copy",
      set("sidecars", "copy"), optionHelp(app, "images", "sidecars")),
      more(t("More image options"), ["webp_lossless", "keep_alpha", "keep_icc_profile", "keep_animation"].some((k) => k in i),
        i.ext === ".webp" ? check(t("Lossless WebP"), i.webp_lossless ?? false, set("webp_lossless", false),
          optionHelp(app, "images", "webp_lossless")) : null,
        check(t("Keep transparency"), i.keep_alpha ?? true, set("keep_alpha", true), optionHelp(app, "images", "keep_alpha")),
        check(t("Keep the colour profile"), i.keep_icc_profile ?? true, set("keep_icc_profile", true),
          optionHelp(app, "images", "keep_icc_profile")),
        check(t("Keep animation"), i.keep_animation ?? true, set("keep_animation", true),
          optionHelp(app, "images", "keep_animation"))),
      handlersField(app, i, changed));
  };
  const toggle = check(t("Resize or convert the images"), !!img(), (on) => {
    state.images = on ? { max_short_side: 1024, delete_original: true } : null;
    draw();
    changed();
  }, t("With libvips, keeping transparency, depth and colour profiles. Videos and other files are saved as they are, " +
    "unless other code an extension adds takes them."));
  draw();
  return h("div.stack", toggle, body);
}

/** How the files are fetched: which of the site's files, other sources, transfers at once. */
function downloadSection(app, state, changed) {
  const d = (state.download ||= {});
  const set = (key, fallback) => (value) => {
    if (value === fallback) delete d[key]; else d[key] = value;
    changed();
  };
  const variants = app.catalog?.site?.variants || [VARIANT];
  const variant = select(t("Which file"), variants.map((v) => [v, v === VARIANT ? t("The original, as uploaded") : v]),
    d.cdn?.variant ?? VARIANT, (v) => {
      if (v === VARIANT) delete d.cdn; else d.cdn = { ...d.cdn, variant: v };
      changed();
    }, cdnHelp(app, "variant"));
  const at = h("input.input", { type: "number", min: 1, max: MAX_CONCURRENCY, value: d.concurrency ?? CONCURRENCY,
    "aria-label": t("Transfers at once") });
  at.addEventListener("change", () => {
    const n = Math.min(MAX_CONCURRENCY, Math.max(1, Math.round(Number(at.value)) || CONCURRENCY));
    at.value = n;
    set("concurrency", CONCURRENCY)(n);
  });
  // Megabytes a second here, bytes a second in the library; empty for no limit.
  const speed = h("input.input", { type: "number", min: 0.1, step: 0.1, value: d.max_speed ? d.max_speed / MB : "",
    placeholder: t("No limit"), "aria-label": t("Speed limit in megabytes a second") });
  speed.addEventListener("change", () => {
    const mb = Number(speed.value);
    set("max_speed", null)(mb > 0 ? Math.round(mb * MB) : null);
  });
  return h("div.stack",
    h("div.field-row", variant,
      h("div.field", h("label.field-label", { "data-tip": optionHelp(app, "download", "concurrency") }, t("Transfers at once")), at)),
    more(t("More download options"), ["try_alt_sources", "verify_md5", "max_speed"].some((k) => k in d),
      check(t("Try the post's other sources when the site has no file"), d.try_alt_sources ?? true,
        set("try_alt_sources", true), optionHelp(app, "download", "try_alt_sources")),
      check(t("Check each original against the site's md5"), d.verify_md5 ?? true,
        set("verify_md5", true), optionHelp(app, "download", "verify_md5")),
      h("div.field", h("label.field-label", { "data-tip": optionHelp(app, "download", "max_speed") }, t("Speed limit (MB/s)")),
        speed)));
}

/** Which posts a post id file lists, as the library names them. */
const POST_ID_FILES = [
  ["saved", N_("Saved this time"), N_("The posts whose files landed in this save.")],
  ["already_there", N_("Already there"), N_("The posts whose files were there from before, and were not fetched again.")],
  ["failed", N_("Could not be had"), N_("The posts the site no longer has, or that failed every try.")],
  ["selected", N_("Everything the search selected"), N_("Every post the batch selected, whatever became of it.")],
];

/** The reports a save writes, in a line. */
function reportLine(state) {
  const r = state.reports || {};
  const folder = r.folder ?? "_reports";
  if (!folder) return t("No reports.");
  const tables = r.tables ?? "parquet";
  const parts = [r.summary !== false ? t("a summary") : null,
    tables !== "none" ? t("each step's outcome as {format}", { format: tables === "csv" ? "CSV" : "Parquet" }) : null, // i18n: code
    r.post_ids?.length ? t("post id files ({which})", { which: r.post_ids.join(", ").replace(/_/g, " ") }) : null].filter(Boolean);
  return t("Into {folder}: {what}.", { folder, what: parts.join(", ") || t("nothing") });
}

/** What a save writes about itself: where, a summary, each step's table, post id files --
 * as a line, with the choices under "More". */
function reportSection(app, state, changed) {
  const r = (state.reports ||= {});
  const line = liveSummary(() => reportLine(state));
  // Only what differs from the library's defaults is kept, as the profile keeps it.
  const set = (key, value, fallback) => {
    if (JSON.stringify(value) === JSON.stringify(fallback)) delete r[key]; else r[key] = value;
    line.refresh();
    changed();
  };
  const o = state.tag_options;
  const help = (field) => optionHelp(app, "reports", field);
  const folder = h("input.input", { value: r.folder ?? "_reports", placeholder: t("none: no reports"),
    "aria-label": t("Reports folder"), spellcheck: false });
  folder.addEventListener("input", () => set("folder", folder.value.trim(), "_reports"));
  const lists = new Set(r.post_ids || []);
  return h("div.stack", line.el, more(t("More report options"), Object.keys(r).length > 0 || o.write_tag_counts === false,
    h("div.field", h("label.field-label", { "data-tip": help("folder") }, t("Folder, within the save's")), folder),
    check(t("A summary of the run (run.json)"), r.summary !== false, (on) => set("summary", on, true), help("summary")),
    select(t("Each step's outcome, per batch"), [["parquet", t("Parquet (small, for tools)")],
      ["csv", t("CSV (opens in a spreadsheet)")], ["none", t("Not written")]], r.tables ?? "parquet",
    (v) => set("tables", v, "parquet"), help("tables")),
    h("h4.subsection-title", t("Post id files")),
    h("p.field-help", t("A text file per batch, with one id per line. Link it as a post list (Lists) to search it or " +
      "leave it out of a search, or keep it for your own tools.")),
    POST_ID_FILES.map(([key, label, tip]) => check(t(label), lists.has(key), (on) => {
      if (on) lists.add(key); else lists.delete(key);
      set("post_ids", [...lists].sort(), []);
    }, t(tip))),
    select(t("Write"), [["id", t("Post ids")], ["md5", t("md5s (the same image on every site)")]], r.post_ids_as ?? "id",
      (v) => set("post_ids_as", v, "id"), help("post_ids_as")),
    select(t("Put them"), [["reports", t("With the reports")], ["batch", t("In each batch's folder, beside its files")]],
      r.post_ids_in ?? "reports", (v) => set("post_ids_in", v, "reports"), help("post_ids_in")),
    check(t("With tag files, the tag counts per category beside them"), o.write_tag_counts ?? true, (on) => {
      if (on) delete o.write_tag_counts; else o.write_tag_counts = false;
      changed();
    }, optionHelp(app, "tag_files", "write_tag_counts"))));
}

/** The dialog's sections, for a save of a search or a collection's options. */
export function saveSections(app, state, changed, { where = true } = {}) {
  return [
    where ? h("section.save-section", h("h3.section-title", t("Where")), whereSection(app, state, changed, { compact: false })) : null,
    h("section.save-section", h("h3.section-title", t("Tag files")), tagSection(app, state, changed)),
    h("section.save-section", h("h3.section-title", t("Images")), imageSection(app, state, changed)),
    h("section.save-section", h("h3.section-title", t("Downloading")), downloadSection(app, state, changed)),
    h("section.save-section", h("h3.section-title", t("Each time")),
      check(t("Leave out posts saved here before"), state.skip_obtained, (on) => { state.skip_obtained = on; changed(); },
        t("The folder keeps a record of what was saved into it. With this on, those posts are left out."))),
    stagesSection(app, state, changed),
    h("section.save-section", h("h3.section-title", t("Reports")), reportSection(app, state, changed)),
  ];
}

function presetBar(app, state, reset) {
  const mine = () => Object.entries(app.settings.save_presets || {});
  const choice = h("select.select", { "aria-label": t("Preset") });
  const draw = () => fill(choice, h("option", { value: "" }, t("Choose a preset…")),
    h("optgroup", { label: t("Built in") }, SAVE_PRESETS.map((p) => h("option", { value: `built:${p.id}` }, t(p.label)))),
    mine().length ? h("optgroup", { label: t("Yours") }, mine().map(([name]) => h("option", { value: `mine:${name}` }, name))) : null);
  draw();
  choice.addEventListener("change", () => {
    const [kind, id] = [choice.value.slice(0, choice.value.indexOf(":")), choice.value.slice(choice.value.indexOf(":") + 1)];
    const preset = kind === "built" ? SAVE_PRESETS.find((p) => p.id === id)?.options : app.settings.save_presets?.[id];
    choice.value = "";
    if (preset) reset({ ...copy(DEFAULTS), ...copy(preset), dest: state.dest });
  });
  const keep = h("button.button", { type: "button", "data-tip": t("Keep these choices under a name, to start a later save from them.") },
    t("Keep as a preset…"));
  keep.addEventListener("click", () => {
    const name = h("input.input", { "aria-label": t("Preset name"), required: true, maxlength: 60 });
    let dialog = null;
    const form = h("form.stack", { onsubmit: async (event) => {
      event.preventDefault();
      await app.saveSettings({ save_presets: { ...(app.settings.save_presets || {}), [name.value.trim()]: choicesToKeep(state) } });
      dialog.close();
      draw();
      app.toast(t("Kept as “{name}”.", { name: name.value.trim() }), "ok");
    } }, h("div.field", h("label.field-label", t("Name")), name),
    h("div.button-row", h("button.button.primary", { type: "submit" }, t("Keep"))));
    dialog = openDialog({ title: t("Keep as a preset"), size: "s", body: form });
  });
  const forget = h("button.button", { type: "button", hidden: !mine().length, "data-tip": t("Delete one of your presets.") },
    t("Delete one…"));
  forget.addEventListener("click", () => {
    const which = h("select.select", { "aria-label": t("Preset") }, mine().map(([n]) => h("option", { value: n }, n)));
    const dialog = openDialog({ title: t("Delete a preset"), size: "s", body: which,
      actions: [h("button.button.primary", { type: "button", onclick: async () => {
        const next = { ...(app.settings.save_presets || {}) };
        delete next[which.value];
        await app.saveSettings({ save_presets: next });
        dialog.close();
        draw();
        forget.hidden = !mine().length;
      } }, t("Delete"))] });
  });
  return h("div.preset-bar", choice, keep, forget);
}

// ------------------------------------------------------------------- dialog and panel

export function openSaveDialog(app) {
  let state = { ...startingOptions(app), dest: startingFolder(app) };
  const settings = h("div.save-settings");
  const preview = h("aside.save-preview", { "aria-live": "polite", "aria-label": t("What would be saved") });
  const go = h("button.button.primary", { type: "button", disabled: true }, t("Save"));
  const title = () => tn("Save {n} post", "Save {n} posts", which.count());
  let dialog = null;
  let seq = 0;

  const plan = async () => {
    const mine = ++seq;
    go.disabled = true;
    setLoading(preview, true);
    try {
      await app.qc.settled;
      const p = await app.api.op("save_plan", saveArgs(app, state, which.names()), { channel: "save-plan" });
      if (mine !== seq) return;
      fill(preview, loadingBar(), planSummary(p, () => { state.skip_obtained = false; build(); changed(); }),
        p.previews.length ? [h("h4.subsection-title", t("The first posts, as they would be saved")),
          app.qc?.multi ? h("p.field-help", t("A name two sites' posts would share is told apart, as {a} and {b}.",
            { a: clashExample(state, "e621", "e621"), b: clashExample(state, "danbooru", "danbooru") })) : null,
          previewCards(app, p)] : null);
      go.textContent = tn("Save {n} post", "Save {n} posts", p.posts);
      go.disabled = p.posts === 0 || !state.dest.trim();
      markInvalid(settings);
    } catch (err) {
      if (mine === seq && err.status !== 409) {
        fill(preview, loadingBar(), h("p.error", err.message));
        markInvalid(settings, err.fieldPath);
      }
    } finally {
      if (mine === seq) setLoading(preview, false);
    }
  };
  const later = debounce(plan, 350);
  const changed = () => { remember(app, state); later(); };
  const which = postsChoice(app, () => {
    if (!dialog) return;
    dialog.box.querySelector(".dialog-title").textContent = title();
    plan();
  });
  const build = () => fill(settings, which.el,
    presetBar(app, state, (next) => { state = next; build(); changed(); }),
    saveSections(app, state, changed));
  build();

  go.addEventListener("click", async () => {
    try {
      await startSave(app, state, which.names());
      dialog.close();
    } catch (err) {
      app.toast(err.message, "error");
      markInvalid(settings, err.fieldPath);
    }
  });
  dialog = openDialog({ id: "save", title: title(), size: "l",
    body: h("div.save-dialog", settings, h("div.save-preview-wrap", loadingBar(), preview)),
    actions: [h("button.button", { type: "button", onclick: () => dialog.close() }, t("Cancel")), go],
    onClose: () => { off(); which.destroy(); seq += 1; } });
  const off = app.store.on("revision", plan);
  plan();
}

/** The Save panel: the everyday choices, the plan, and the dialog for the rest. */
export function saveForm(app, { compact = true } = {}) {
  const state = { ...startingOptions(app), dest: startingFolder(app) };
  const planBox = h("div.plan", { "aria-live": "polite" });
  const extras = h("p.field-help");
  const go = h("button.button.primary", { type: "submit", disabled: true }, t("Save"));
  let seq = 0;
  let planning = false;

  const describeExtras = () => {
    const parts = [];
    if (state.tag_files && Object.keys(state.tag_options).length) parts.push(t("tag files your way"));
    if (state.images) {
      const i = state.images;
      const as = i.ext && i.ext !== "same" ? i.ext.slice(1) : null;
      parts.push(i.max_short_side
        ? (as ? t("images to {px} px as {type}", { px: i.max_short_side, type: as }) : t("images to {px} px", { px: i.max_short_side }))
        : (as ? t("images converted as {type}", { type: as }) : t("images converted")));
    }
    if (state.download?.cdn?.variant) parts.push(t("the {variant} files", { variant: state.download.cdn.variant }));
    if (state.reports?.post_ids?.length) parts.push(t("post id files ({which})", { which: state.reports.post_ids.join(", ").replace(/_/g, " ") }));
    fill(extras, parts.length ? `${t("Also: {what}.", { what: parts.join("; ") })} ` : "",
      h("button.link-button", { type: "button", onclick: () => openSaveDialog(app) }, t("More options…")));
  };

  const plan = async () => {
    const mine = ++seq;
    planning = true;
    go.disabled = true;
    setLoading(form, true);
    try {
      await app.qc.settled;
      if (mine !== seq) return;
      const p = await app.api.op("save_plan", saveArgs(app, state, which.names()), { channel: "save-plan" });
      if (mine !== seq) return;
      fill(planBox, planSummary(p, () => { state.skip_obtained = false; draw(); changed(); plan(); }),
        p.examples.length ? h("details", h("summary", t("Example files")),
        h("ul.plain.examples", p.examples.map((e) => h("li", h("code", e))))) : null);
      go.textContent = tn("Save {n} post", "Save {n} posts", p.posts);
      go.disabled = p.posts === 0;
    } catch (err) {
      if (mine === seq && err.status !== 409) fill(planBox, h("p.error", err.message));
    } finally {
      if (mine === seq) { planning = false; setLoading(form, false); }
    }
  };
  // The plan shown, or on its way, is for the choices or the search before this one: its
  // count leaves the button with it.
  const unplanned = () => {
    seq += 1;
    planning = false;
    setLoading(form, false);
    clear(planBox);
    go.disabled = true;
    go.textContent = t("Save");
  };
  const changed = () => { remember(app, state); describeExtras(); unplanned(); };
  // Other posts, by a pick or another search: a plan still on its way, asked for a moment
  // too early, is made of these instead.
  const otherPosts = () => {
    const asked = planning;
    unplanned();
    if (asked || (!compact && form.isConnected)) plan();
  };
  const which = postsChoice(app, otherPosts);

  const fields = h("div");
  const draw = () => fill(fields, whereSection(app, state, changed, { compact: true }),
    check(t("Tag file beside each image"), state.tag_files, (on) => { state.tag_files = on; changed(); },
      t("Write a .txt of each post's tags beside its file, in category order.")),
    check(t("Leave out posts saved here before"), state.skip_obtained, (on) => { state.skip_obtained = on; changed(); },
      t("The folder keeps a record of what was saved into it. With this on, those posts are left out.")));
  const form = h("form.save-form.stack", { onsubmit: async (event) => {
    event.preventDefault();
    try { await startSave(app, state, which.names()); } catch (err) {
      app.toast(err.message, "error");
      markInvalid(fields, err.fieldPath);
    }
  } }, loadingBar(), which.el, fields, extras, planBox,
  h("div.button-row", h("button.button", { type: "button", onclick: plan }, t("Check plan")), go));
  draw();
  describeExtras();
  // The dialog changed the choices: show them here too.
  const offSettings = app.store.on("settings", () => {
    const kept = app.settings.save_options || {};
    const { dest, ...mine } = state;
    const folder = app.settings.save_folder || dest;
    if (JSON.stringify(kept) === JSON.stringify(mine) && folder === dest) return;
    Object.assign(state, { ...copy(DEFAULTS), ...copy(kept), dest: folder });
    draw();
    describeExtras();
    unplanned();
  });
  const offRevision = app.store.on("revision", otherPosts);
  form.destroy = () => { offSettings(); offRevision(); which.destroy(); };
  return form;
}
