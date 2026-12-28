// What can be done with the selection: contributed actions (app.registerAction),
// offered in the toolbar, the File menu and the results' right-click menu. Saving
// itself is in save.js.

import { h, clear, copyText, fill } from "../core/dom.js";
import { openPopover, closePopover } from "../core/popover.js";
import { openDialog } from "../core/dialog.js";
import { loadingBar, setLoading } from "./panels.js";
import { openSaveDialog } from "./save.js";
import { folderField } from "../core/form.js";


import { heldKey } from "../core/keymap.js";
import { t, tn } from "../core/i18n.js";
export function openCollectDialog(app) {
  const body = h("div.stack.is-loading", loadingBar(), h("p.muted", t("Loading collections…")));
  const dialog = openDialog({ title: t("Add to a collection"), size: "s", body });
  app.api.op("profiles", { db: app.store.get("db") }).then(({ profiles, templates }) => {
    setLoading(body, false);
    const usable = profiles.filter((p) => !p.error);
    const profile = h("select.select", { "aria-label": t("Collection") },
      usable.map((p) => h("option", { value: p.name }, p.title)),
      h("option", { value: "" }, t("A new collection…")));
    const newName = h("input.input", { placeholder: t("Name of the new collection"), "aria-label": t("New collection name") });
    const template = h("select.select", { "aria-label": t("Start from") },
      templates.map((tpl) => h("option", { value: tpl.name, selected: tpl.name === "empty" }, tpl.name)));
    const tag = (app.store.get("terms") || []).find((term) => term.kind === "tag");
    const batch = h("input.input", { value: tag ? tag.label : "batch", "aria-label": t("Batch name") });
    // Where the new collection saves: its own folder if one is given, else the usual
    // one in the database's folder, shown in full as the name is typed.
    const where = folderField(app, { label: t("The collection's folder"), required: false });
    const usual = () => {
      const pattern = templates.find((tpl) => tpl.name === template.value)?.folder || "";
      where.input.placeholder = pattern.replace("{name}", newName.value.trim() || t("its name"));
    };
    newName.addEventListener("input", usual);
    template.addEventListener("change", usual);
    usual();
    const fresh = h("div.stack", h("div.field", h("label.field-label", t("New collection")), newName),
      h("div.field", h("label.field-label", { "data-tip": templates.map((tpl) => `${tpl.name}: ${tpl.help}`).join("\n") }, t("Start from")), template),
      where.element, h("p.field-help", t("Left empty, it saves into the folder shown, in the database's folder.")));
    const shared = h("p.warn", { hidden: true });
    const folder = h("select.select", { "aria-label": t("Folder") });
    const drawFolders = (batches = {}) => {
      const options = [["", t("Its own, named after the batch")], [".", t("The collection's folder itself")],
        ...Object.entries(batches).map(([name, b]) => [b.dest || name, t("Shared with {name} ({folder})", { name, folder: b.dest || name })])];
      fill(folder, [...new Map(options)].map(([value, label]) => h("option", { value }, label)));
    };
    drawFolders();
    const sync = async () => {
      fresh.hidden = profile.value !== "";
      shared.hidden = true;
      drawFolders();
      if (!profile.value) return;
      try {
        const info = await app.api.op("profile", { db: app.store.get("db"), name: profile.value });
        drawFolders(info.profile.batches || {});
        if (info.shared) {
          shared.textContent = t("This collection also applies “{text}” to every batch. Change that in Collections.",
            { text: info.shared });
          shared.hidden = false;
        }
      } catch { /* shown when adding */ }
    };
    profile.addEventListener("change", sync);
    sync();
    const form = h("form.stack", {
      onsubmit: async (event) => {
        event.preventDefault();
        try {
          let name = profile.value;
          if (!name) {
            name = newName.value.trim();
            await app.api.op("profile_new", { db: app.store.get("db"), template: template.value, name,
              output_dir: where.input.value.trim() || null });
          }
          await app.api.op("profile_add_batch", { db: app.store.get("db"), profile: name,
            batch: batch.value.trim(), query: app.store.get("query"), dest: folder.value || null,
            ...(app.qc?.sitesArgs || {}) });
          dialog.close();
          app.toast(t("Added to {name}.", { name }), "ok");
          app.emit("collections-changed");
        } catch (err) { app.toast(err.message, "error"); }
      },
    }, h("div.field", h("label.field-label", t("Collection")), profile), fresh, shared,
    h("div.field", h("label.field-label", t("Batch name")), batch),
    h("div.field", h("label.field-label", { "data-tip": t("Batches sharing a folder never save a post twice: " +
      "each leaves out what an earlier one saved there.") }, t("Folder")), folder),
    h("div.button-row", h("button.button.primary", { type: "submit" }, t("Add to collection"))));
    fill(body, loadingBar(), form);
  }).catch((err) => fill(body, h("p.error", err.message)));
}

function pythonValue(value) {
  if (Array.isArray(value)) return `[${value.map(pythonValue).join(", ")}]`;
  if (value && typeof value === "object") {
    return `{${Object.entries(value).map(([k, v]) => `${JSON.stringify(k)}: ${pythonValue(v)}`).join(", ")}}`;
  }
  if (value === true) return t("True");
  if (value === false) return t("False");
  if (value === null) return t("None");
  return JSON.stringify(value);
}

/** The query in each form it can be copied as. */
/** The search in each form it can be copied as: [id, its name, the text, help]. */
export function queryForms(app) {
  const query = app.store.get("query") || {};
  return [
    ["text", t("search text"), app.store.get("text") || "", t("What you would type into the search box.")],
    ["python", "Python", `Query(${Object.entries(query).map(([k, v]) => `${k}=${pythonValue(v)}`).join(", ")})`, // i18n: code
      t("from boorulab import Query, Workspace; ws.page(Query(...)).")],
    ["json", "JSON", JSON.stringify(query, null, 2), t("The query as a collection or a saved search keeps it.")],
  ];
}

/** Copy the search as "text", "python" or "json". */
export async function copyQueryAs(app, form) {
  const [, name, text] = queryForms(app).find(([id]) => id === form);
  app.toast((await copyText(text)) ? t("Copied as {form}.", { form: name }) : t("The clipboard refused."), "ok");
}

function copyAs(app, anchor) {
  openPopover(anchor, h("div.stack", queryForms(app).map(([form, name, text, tip]) => h("div.copy-row",
    h("button.button", { type: "button", "data-tip": tip, onclick: () => { copyQueryAs(app, form); closePopover(); } },
      t("Copy as {form}", { form: name })),
    h("pre.copy-preview", text)))), { label: t("Copy the query"), width: "420px", align: "end" });
}

export function registerCoreActions(app) {
  const live = (app) => !!app.qc?.live;
  app.registerAction({ id: "keep", label: t("Keep these…"), order: 5, primary: true, shown: live,
    enabled: (app) => (app.store.get("posts") || []).length > 0,
    help: t("Fetch what this live search finds into a database of its own, where every filter, " +
      "the statistics and saving work."), run: (app) => app.emit("live-keep") });
  const found = (a) => !!a.store.get("count") && !a.store.get("idle");
  // Several sites searched together save and collect too: each picture once.
  app.registerAction({ id: "save", label: t("Save…"), order: 10, primary: true, command: "file.save", shown: (a) => !live(a),
    enabled: found,
    why: (a) => (!found(a) ? t("Nothing to save yet: this search hasn't found any posts.") : null),
    help: t("Save these posts into a folder, laid out your way. The plan shows first."),
    run: (app) => openSaveDialog(app) });
  app.registerAction({ id: "collect", label: t("Add to collection…"), order: 20, command: "file.collect",
    shown: (a) => !live(a),
    enabled: found,
    why: (a) => (!found(a) ? t("Nothing to add yet: this search hasn't found any posts.") : null),
    help: t("Keep this search as a batch of a collection, to save or update later."),
    run: (app) => openCollectDialog(app) });
  app.registerAction({ id: "copy", label: t("Copy as…"), order: 30, enabled: (app) => !app.store.get("idle"),
    help: t("Copy the search as text, Python or JSON."),
    run: (app, anchor) => copyAs(app, anchor) });
}

/** "6 picked", with a way to let go, while several posts are picked. */
export function pickedBadge(app) {
  const label = h("span");
  const box = h("span.picked-badge", { hidden: true, "data-tip": t("Right-click a picked post to act on all of them. " +
    "Save… can save only these. {ctrl}-click adds or removes one, and Shift-click picks a run.", { ctrl: heldKey("Ctrl") }) }, label,
  h("button.chip-remove", { type: "button", "aria-label": t("Pick none"),
    onclick: () => app.store.set({ picked: new Set(), pickAnchor: null }) }, "×"));
  app.store.on("picked", (state) => {
    const n = state.picked?.size || 0;
    box.hidden = n < 2;
    label.textContent = tn("{n} picked", "{n} picked", n);
  });
  return box;
}

/** The actions as toolbar buttons, enabled once a search selects something. */
export function actionButtons(app) {
  const box = h("div.actions", { role: "group", "aria-label": t("Actions") });
  const render = () => {
    const count = app.store.get("count");
    const usable = !!count && !app.store.get("idle");
    clear(box);
    for (const action of app.sorted("actions")) {
      if (action.shown && !action.shown(app)) continue;
      const on = action.enabled ? action.enabled(app) : usable;
      const button = h(`button.button${action.primary ? ".primary" : ""}`, {
        // A greyed-out button says why it's off, and what to do, in place of its help.
        type: "button", "data-tip": (!on && action.why?.(app)) || action.help, dataset: { action: action.id },
        "data-tip-kbd": app.keysFor(action.command || `action.${action.id}`)[0],
        disabled: !on,
        onclick: () => { try { action.run(app, button); } catch (err) { app.toast(`${action.label}: ${err.message}`, "error"); } },
      }, action.label);
      box.append(button);
    }
  };
  app.store.on(["count", "idle", "db", "posts", "alsoDbs"], render);
  app.on("contribution", ({ kind }) => { if (kind === "actions") render(); });
  render();
  return box;
}
