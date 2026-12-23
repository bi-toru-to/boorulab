// Post lists in the app: adding picked posts to one, moving a long id term into one,
// linking a file kept elsewhere, and making one of the files already on disk. A list is a file of ids or md5s that a search
// names -- list:name, -list:name -- so the search text stays short.

import { h, num } from "../core/dom.js";
import { openDialog } from "../core/dialog.js";
import { metaTerm } from "./query.js";
import { browseButton, folderField } from "../core/form.js";

import { t, tn } from "../core/i18n.js";
/** How often a list being made from files is asked after, in milliseconds. */
const POLL = 1000;

function nameField(app, placeholder) {
  const names = (app.store.get("lists") || []).map((l) => l.name);
  const id = `list-names-${Math.random().toString(36).slice(2, 8)}`;
  const input = h("input.input", { placeholder, "aria-label": t("List name"), list: id, required: true, maxlength: 80 });
  return { input, element: h("div.field", h("label.field-label", t("List")), input,
    h("datalist", { id }, names.map((n) => h("option", { value: n })))) };
}

/** Add posts to a list (an existing one, or a new one by typing its name). */
export function addToList(app, ids, { then } = {}) {
  const name = nameField(app, t("rejects, keepers…"));
  let dialog = null;
  const form = h("form.stack", { onsubmit: async (event) => {
    event.preventDefault();
    try {
      const r = await app.api.op("list_add", { name: name.input.value.trim(), entries: ids });
      dialog.close();
      app.emit("lists-changed");
      app.toast(tn("{name} now holds {n} post.", "{name} now holds {n} posts.", r.count, { name: r.name }), "ok");
      then?.(r.name);
    } catch (err) { app.toast(err.message, "error"); }
  } }, name.element,
  h("p.field-help", tn("{n} post. A list is a text file of ids, one per line, in the config folder's lists. You can edit it any time.",
    "{n} posts. A list is a text file of ids, one per line, in the config folder's lists. You can edit it any time.", ids.length)),
  h("div.button-row", h("button.button.primary", { type: "submit" }, t("Add to the list"))));
  dialog = openDialog({ title: t("Add to a list"), size: "s", body: form });
}

/** Replace a long id: or -id: term with a list holding the same posts. */
export function moveIntoList(app, term) {
  const exclude = term.text.startsWith("-");
  const ids = term.text.replace(/^-?id:/, "").replace(/^"|"$/g, "").split(",").filter(Boolean);
  addToList(app, ids, { then: (name) => app.qc.replaceTerm(term.text, listTerm(name, exclude)) });
}

/** The search term for a list, quoted when its name holds a space. */
export function listTerm(name, exclude = false) {
  return metaTerm("list", name, { exclude });
}

/** A list name from a file's name: what a name may hold, the rest as "_". */
function nameFromFile(path) {
  const stem = path.split(/[\\/]/).pop().replace(/\.[^.]*$/, "");
  return stem.replace(/[^\w .-]/g, "_").replace(/^[^\w]+/, "").slice(0, 80);
}

/** A list of the posts the files in a folder are, by their md5s: search them, or leave
 * out what is already on disk. Reading the files is a job; the list is offered when done. */
export function listFromFiles(app) {
  const name = nameField(app, t("on disk, my archive…"));
  const folder = folderField(app, { label: t("Folder"), placeholder: "D:/pictures" });
  const deep = h("input", { type: "checkbox", checked: true });
  let dialog = null;
  const form = h("form.stack", { onsubmit: async (event) => {
    event.preventDefault();
    const named = name.input.value.trim();
    try {
      const job = await app.api.op("list_from_files", { db: app.store.get("db"), name: named,
        folder: folder.input.value.trim(), recursive: deep.checked });
      dialog.close();
      app.emit("job-started", job);
      app.toast(t("Reading the files. Progress shows in Jobs."), "info");
      const done = await finished(app, job.id);
      app.emit("lists-changed");
      if (done.state !== "done") return;
      const r = done.result;
      app.toast(tn("{name}: {n} file, {found} of them posts here.", "{name}: {n} files, {found} of them posts here.", r.count,
        { name: named, found: num(r.found) }), "ok",
        { label: t("Leave them out"), run: () => app.qc.addTerm(listTerm(named, true)) });
    } catch (err) { app.toast(err.message, "error"); }
  } }, folder.element, name.element,
  h("label.check", deep, t(" Its folders' files too")),
  h("p.field-help", t("Each file's md5, which is the same on every site, goes in the list, whatever the file is named. " +
    "Then list:name searches those posts, and -list:name leaves out what you already have. Tag files, " +
    "reports and unfinished downloads are skipped.")),
  h("div.button-row", h("button.button.primary", { type: "submit" }, t("Make the list"))));
  dialog = openDialog({ title: t("A list of the files on disk"), size: "s", body: form });
}

/** The job once it has stopped running. */
async function finished(app, id) {
  for (;;) {
    const job = await app.api.op("job", { id });
    if (!["queued", "running"].includes(job.state)) return job;
    await new Promise((resolve) => { setTimeout(resolve, POLL); });
  }
}

export function linkFile(app) {
  const name = nameField(app, t("Name for it"));
  const path = h("input.input", { placeholder: "C:/Users/me/ids.txt", "aria-label": t("File path"),
    required: true, spellcheck: false });
  const browse = browseButton(app, { title: t("Choose a file of post ids or md5s"),
    tip: t("Choose the file in your system's file dialog"),
    onPath: (chosen) => {
      path.value = chosen;
      if (!name.input.value.trim()) name.input.value = nameFromFile(chosen);
    } });
  let dialog = null;
  const form = h("form.stack", { onsubmit: async (event) => {
    event.preventDefault();
    const named = name.input.value.trim();
    try {
      await app.api.op("list_link", { name: named, path: path.value.trim() });
      dialog.close();
      app.emit("lists-changed");
      app.toast(t("Linked: search with {term}.", { term: listTerm(named) }), "ok");
    } catch (err) { app.toast(err.message, "error"); }
  } }, h("div.field", h("label.field-label", t("File")), h("div.input-row", path, browse)), name.element,
  h("p.field-help", t("A text file of post ids or md5s, one per line. It stays where it is " +
    "and is read on every search, so editing it changes what the next search finds.")),
  h("div.button-row", h("button.button.primary", { type: "submit" }, t("Link the file"))));
  dialog = openDialog({ title: t("Link a file of posts"), size: "s", body: form });
}
