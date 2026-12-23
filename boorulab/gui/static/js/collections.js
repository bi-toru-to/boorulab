// The Collections screen: profiles kept beside the database -- named sets of batches,
// each a search and a folder. Plan one (a dry run: posts, size, folders, steps), run
// it with progress, open a batch's search in the Workbench, or remove a batch. Its
// saving options -- names, tag files, images, the record, reports -- open in the Save
// dialog's own sections.

import { h, num, bytes, fill } from "./core/dom.js";
import { openDialog } from "./core/dialog.js";
import { loadingBar, setLoading } from "./workbench/panels.js";
import { databasePicker } from "./workbench/sites.js";
import { saveSections } from "./workbench/save.js";
import { samePath } from "./sources.js";

import { t, tn } from "./core/i18n.js";

export function collectionsScreen(container, app) {
  const listBody = h("div");
  const detailBody = h("div");
  const list = h("nav.master-list", { "aria-label": t("Collections") }, loadingBar(), databasePicker(app, { live: false }), listBody);
  const detail = h("section.master-detail", { "aria-live": "polite" }, loadingBar(), detailBody);
  let pending = 0;
  // Loading shows where it happens and on the screen's tab.
  const busy = async (el, work) => {
    pending += 1;
    setLoading(el, true);
    app.emit("screen-busy", { id: "collections", busy: true });
    try { return await work(); } finally {
      pending -= 1;
      setLoading(el, false);
      if (!pending) app.emit("screen-busy", { id: "collections", busy: false });
    }
  };
  container.append(h("div.master", list, detail));
  let selected = null;
  const db = () => app.store.get("db");

  const drawList = async () => {
    let data;
    try { data = await busy(list, () => app.api.op("profiles", { db: db() })); } catch (err) {
      fill(listBody, h("p.error", err.message));
      return;
    }
    fill(listBody, h("h2.screen-title", t("Collections")));
    if (!data.profiles.length) {
      listBody.append(h("p.muted", t("A collection is a set of batches, each a search and a folder, that you save and keep up to date together.")));
    }
    listBody.append(h("ul.plain.master-items", data.profiles.map((p) => h("li",
      { dataset: { context: "collection", name: p.name } },
      h("button.master-item", { type: "button", "aria-current": String(p.name === selected),
        "data-tip": p.error || p.description || p.output_dir,
        onclick: () => { selected = p.name; drawList(); drawDetail(); } },
      h("span.master-name", p.title),
      h("span.muted", p.error ? t("Cannot be read") : p.batches.length && p.batches[0] !== "(one batch)" // i18n: code
        ? tn("{n} batch", "{n} batches", p.batches.length) : t("No batches yet")))))));
    const name = h("input.input", { placeholder: t("Name"), "aria-label": t("Name of the new collection"), required: true });
    const template = h("select.select", { "aria-label": t("Start from") },
      data.templates.map((tpl) => h("option", { value: tpl.name, selected: tpl.name === "empty" },
        tpl.name === "empty" ? t("Empty") : t("Example: {name}", { name: tpl.name }))));
    template.dataset.tip = data.templates.map((tpl) => `${tpl.name}: ${tpl.help}`).join("\n");
    listBody.append(h("form.stack.new-collection", {
      onsubmit: async (event) => {
        event.preventDefault();
        try {
          const made = await app.api.op("profile_new", { db: db(), template: template.value, name: name.value.trim() });
          selected = made.name;
          drawList();
          drawDetail();
        } catch (err) { app.toast(err.message, "error"); }
      },
    }, h("h3.section-title", t("New collection")), name,
    h("div.field", h("label.field-label", t("Start from")), template),
    h("button.button", { type: "submit" }, t("Create"))));
  };

  const drawDetail = async () => {
    if (!selected) {
      fill(detailBody, h("div.empty", h("p", t("Choose a collection, or create one.")),
        h("p.muted", t("In the Workbench, “Add to collection…” keeps the current search as a batch."))));
      return;
    }
    let data;
    try { data = await busy(detail, () => app.api.op("profile", { db: db(), name: selected })); } catch (err) {
      fill(detailBody, h("p.error", err.message));
      return;
    }
    const profile = data.profile;
    const batchNames = Object.keys(profile.batches || {});
    const planBox = h("div.plan", { "aria-live": "polite" });
    const folderTip = t("Right-click to choose another folder: another batch's, to share it.");
    const within = (dest) => (data.folder && dest.startsWith(data.folder) && dest.length > data.folder.length
      ? dest.slice(data.folder.length).replace(/^[\\/]+/, "") : dest);
    const runButton = h("button.button.primary", { type: "button", disabled: true,
      "data-tip": t("Run every batch through its steps. Stopping keeps what is saved, and running again carries on."),
      onclick: async () => {
        try {
          await app.api.op("profile_run", { db: db(), name: selected });
          app.toast(t("Running {name}. Progress shows in Jobs.", { name: profile.name }), "ok");
        } catch (err) { app.toast(err.message, "error"); }
      } }, t("Run"));
    const plan = async () => {
      planBox.classList.add("is-loading");
      try {
        const p = await busy(detail, () => app.api.op("profile_plan", { db: db(), name: selected },
          { channel: "profile-plan" }));
        const rows = new Map(p.batches.map((b) => [b.name, b]));
        detail.querySelectorAll("tr[data-batch]").forEach((row) => {
          const b = rows.get(row.dataset.batch);
          row.querySelector(".batch-posts").textContent = b ? num(b.posts) : "–";
          row.querySelector(".batch-posts").dataset.tip = b?.shared
            ? t("{n} more are left out: an earlier batch saves them into the same folder.", { n: num(b.shared) }) : "";
          row.querySelector(".batch-bytes").textContent = b ? bytes(b.bytes) : "–";
          // The collection's folder is said in full above: a batch's is said within it.
          const dest = row.querySelector(".batch-dest");
          dest.textContent = b ? within(b.dest) : "";
          dest.dataset.tip = [b?.dest, folderTip].filter(Boolean).join("\n");
        });
        fill(planBox, h("p.plan-lede", tn("{n} post, up to {size}.", "{n} posts, up to {size}.", p.posts, { size: bytes(p.bytes) })),
          h("ul.plain.steps", p.stages.map((s) => h("li", h("strong", s.label || s.name.replace(/_/g, " ")), ": ", s.summary))),
          p.diagnostics.map((d) => h(d.severity === "error" ? "p.error" : "p.warn", d.message)));
        runButton.disabled = p.posts === 0;
      } catch (err) {
        if (err.status !== 409) fill(planBox, h("p.error", err.message));
      } finally {
        planBox.classList.remove("is-loading");
      }
    };
    const shared = data.shared
      ? h("p.shared-query", t("Every batch also uses "), h("code.syntax", data.shared), " ",
        h("button.link-button", { type: "button", "data-tip": t("Stop applying these terms to every batch."),
          onclick: async () => {
            await app.api.op("profile_set_query", { db: db(), profile: selected, query: {} });
            drawDetail();
          } }, t("Clear")))
      : null;
    fill(detailBody,
      h("header.detail-head", h("div.detail-title", h("h2.screen-title", profile.name),
        h("div.button-row",
          h("button.button", { type: "button", "data-tip": t("How it saves, as Save posts sets it: folder, names, " +
            "tag files, images, the record of what was saved, and reports."),
          onclick: () => editOptions(selected) }, t("Saving options…")),
          h("button.button", { type: "button", "data-tip": t("Open the collection's folder in the file manager."),
            onclick: () => revealProfile() }, t("Open the folder")),
          h("button.button", { type: "button", "data-tip": t("Delete this collection. The files it saved stay."),
            onclick: () => deleteCollection(selected) }, t("Delete…")))),
        profile.description ? h("p.muted", profile.description) : null,
        h("p.muted", t("Saves into "), h("code", data.folder || profile.output_dir)), shared));
    if (!batchNames.length) {
      detailBody.append(h("div.empty", h("p", t("No batches yet.")),
        h("p.muted", t("Search in the Workbench, then choose “Add to collection…” to keep that search here as a batch."))));
      return;
    }
    const heads = [t("Batch"), t("Search"), t("Posts"), t("Size"), t("Folder"), ""];
    const label = (i) => ({ label: heads[i] }); // shown beside a figure where the row is stacked
    detailBody.append(
      h("table.table.stacks.batches",
        h("thead", h("tr", heads.map((head) => h("th", { scope: "col" }, head)))),
        h("tbody", batchNames.map((name) => h("tr", {
          dataset: { batch: name, context: "batch", text: data.texts[name] ?? "",
            dest: profile.batches[name]?.dest ?? "", folder: data.folder ?? "" }, tabindex: 0 },
        h("td", { "data-tip": t("Right-click to rename the batch.") }, name),
        h("td", h("code.syntax", data.texts[name] ?? t("(a search the search bar cannot show)"))),
        h("td.num.batch-posts", { dataset: label(2) }, "–"), h("td.num.batch-bytes", { dataset: label(3) }, "–"),
        h("td.batch-dest.muted", { dataset: label(4), "data-tip": folderTip }, ""),
        h("td.row-actions",
          data.texts[name] != null ? h("button.link-button", { type: "button",
            "data-tip": t("Open this batch's search in the Workbench to refine it."),
            onclick: () => openBatch({ text: data.texts[name] }) }, t("Open")) : null,
          profile.batches[name] && data.own?.[name] != null ? h("button.link-button", { type: "button",
            "data-tip": t("Change what this batch searches for. Its folder and the files it saved stay."),
            onclick: () => changeSearch({ batch: name }) }, t("Change the search…")) : null,
          h("button.mini", { type: "button", "aria-label": t("Remove the batch {name}", { name }),
            "data-tip": t("Remove this batch. Files it saved stay where they are."),
            onclick: () => removeBatch({ batch: name }) }, "×")))))),
      h("div.button-row", h("button.button", { type: "button", onclick: plan,
        "data-tip": t("Count each batch's posts and bytes and describe each step, without writing anything.") }, t("Plan")), runButton),
      planBox);
    plan();
  };

  /** The collection's saving options, in the Save dialog's sections. */
  const editOptions = async (name) => {
    let state;
    try { state = await app.api.op("profile_options", { db: db(), name }); } catch (err) {
      app.toast(err.message, "error");
      return;
    }
    const status = h("p.field-help", { "aria-live": "polite" });
    const settings = h("div.save-settings");
    const build = () => fill(settings, saveSections(app, state, () => { status.textContent = ""; }));
    build();
    const keep = h("button.button.primary", { type: "button", onclick: async () => {
      try {
        await app.api.op("profile_set_options", { db: db(), name, options: state });
        dialog.close();
        app.toast(t("{name} saves this way from now on.", { name }), "ok");
        drawDetail();
      } catch (err) {
        status.textContent = err.message;
      }
    } }, t("Keep these options"));
    const dialog = openDialog({ title: t("How {name} saves", { name }), size: "l",
      body: h("div.stack", h("p.muted", t("Every batch saves this way, and each keeps its own search and folder. " +
        "Plan shows what a run would do.")), settings, status),
      actions: [h("button.button", { type: "button", onclick: () => dialog.close() }, t("Cancel")), keep] });
  };

  const revealProfile = (batch) => app.api.op("reveal", { db: db(), profile: selected, batch })
    .catch((err) => app.toast(err.message, "error"));

  const deleteCollection = (name) => {
    const at = db();
    const dialog = openDialog({ title: t("Delete the collection “{name}”?", { name }), size: "s",
      body: h("p", t("The files it saved stay where they are. You can undo this straight after.")),
      actions: [h("button.button", { type: "button", onclick: () => dialog.close() }, t("Keep it")),
        h("button.button.primary", { type: "button", onclick: async () => {
          dialog.close();
          try {
            await app.api.op("profile_delete", { db: at, name });
            if (selected === name) selected = null;
            drawList();
            drawDetail();
            app.toast(t("Deleted “{name}”.", { name }), "ok", { label: t("Undo"), undoes: true, run: async () => {
              await app.api.op("profile_restore", { db: at, name });
              if (db() === at) selected = name;
              drawList();
              drawDetail();
            } });
          } catch (err) { app.toast(err.message, "error"); }
        } }, t("Delete"))] });
  };

  /** Choose a batch's folder: its own, the collection's, or another batch's to share. */
  const chooseFolder = async (ctx) => {
    const info = await app.api.op("profile", { db: db(), name: selected });
    const { folders, current } = folderChoices(info.profile.batches || {}, ctx.batch);
    const choice = h("select.select", { "aria-label": t("Folder") },
      folders.map(([value, label]) => h("option", { value, selected: value === current }, label)));
    const dialog = openDialog({ title: t("Folder for “{batch}”", { batch: ctx.batch }), size: "s",
      body: h("div.stack", choice, h("p.field-help", t("Batches sharing a folder never save a post twice: " +
        "each leaves out what an earlier one saved there."))),
      actions: [h("button.button.primary", { type: "button", onclick: async () => {
        dialog.close();
        if (choice.value === current) return;
        try {
          await app.api.op("profile_set_batch_dest", { db: db(), profile: selected, batch: ctx.batch, dest: choice.value || null });
        } catch (err) { app.toast(err.message, "error"); }
        drawDetail();
      } }, t("Use this folder"))] });
  };

  /** Rename a batch, and its folder with it: its search and its place in the run stay.
   * A name that cannot be used -- another batch's, or no folder name -- is said in the dialog. */
  const renameBatch = async (ctx) => {
    const name = selected, at = db();
    let info;
    try { info = await app.api.op("profile", { db: db(), name }); } catch (err) {
      app.toast(err.message, "error");
      return;
    }
    const before = info.profile;
    const text = h("input.input", { value: ctx.batch, "aria-label": t("Name"), spellcheck: false, maxlength: 100 });
    // A batch saving into a folder of its own chooses what becomes of that folder; one
    // sharing a folder keeps it. A folder of its own can have another name, which is said:
    // then the batch's own name, kept as it is, brings the folder to it.
    const own = (info.folder_follows || []).includes(ctx.batch);
    const dest = before.batches?.[ctx.batch]?.dest;
    const apart = own && !!dest && dest !== ctx.batch;
    const saysNow = dest === "." ? info.folder : info.batch_folders?.[ctx.batch] ?? dest;
    const choice = (value, label) => h("label.check",
      h("input", { type: "radio", name: "rename-folder", value, checked: value === "rename" }), ` ${label}`);
    const folderChoice = own
      ? h("fieldset.plain-fieldset.stack", h("legend.field-label", t("Folder")),
        apart ? h("p.field-help", t("It saves into the folder {folder} now.", { folder: saysNow })) : null,
        choice("rename", t("Rename the folder too: its files go with it, and nothing is fetched again")),
        choice("leave", t("Leave the old folder as it is, and fetch everything again into a new one")))
      : h("p.field-help", t("Its folder stays as it is: {folder}", { folder: saysNow }));
    const status = h("p.error", { "aria-live": "polite", hidden: true });
    const say = (message) => { status.textContent = message; status.hidden = !message; };
    const form = h("form.stack", {
      onsubmit: async (event) => {
        event.preventDefault();
        const to = text.value.trim();
        const folder = form.querySelector("input[name=rename-folder]:checked")?.value || "rename";
        if (to === ctx.batch && !(apart && folder === "rename")) { dialog.close(); return; }
        try {
          const done = await app.api.op("profile_rename_batch", { db: db(), profile: name, batch: ctx.batch, to, folder });
          dialog.close();
          const told = done.folder_kept
            ? t("{old} is {batch} now. Another batch saves into its folder too, so it keeps saving into {folder}.",
              { old: ctx.batch, batch: done.batch, folder: done.folder })
            : done.batch === ctx.batch
              ? t("{batch} saves into a folder of its own name now.", { batch: done.batch })
            : done.folder_moved
              ? t("{old} is {batch} now, and so is its folder.", { old: ctx.batch, batch: done.batch })
              : done.folder_left
                ? t("{old} is {batch} now. Its old folder stays as it is, and the next run fetches everything again into {folder}.",
                  { old: ctx.batch, batch: done.batch, folder: done.folder })
                : t("{old} is {batch} now.", { old: ctx.batch, batch: done.batch });
          // The service undoes a rename exactly or refuses, so Ctrl+Z may ask for it here
          // after the notice has gone too. It then shows the collection it was in.
          const lasting = () => app.store.get("screen") === "collections" && db() === at;
          app.toast(told, "ok", { label: t("Undo"), undoes: true, lasting, about: `${at}/${name}`, run: async () => {
            let undone = true;
            try {
              await app.api.op("profile_rename_undo", { db: at, name, rename: done.rename });
              if (db() === at) selected = name;
              app.toast(t("The rename is undone."), "ok");
            } catch (err) {
              undone = err.fieldPath?.[0] === "rename" ? false : null; // too late, or only for now
              app.toast(err.message, "error");
            }
            drawList();
            drawDetail();
            return undone;
          } });
          drawList();
          drawDetail();
        } catch (err) { say(err.message); text.focus(); }
      },
    }, h("div.field", h("label.field-label", t("Name")), text),
    folderChoice,
    status,
    h("div.button-row", h("button.button", { type: "button", onclick: () => dialog.close() }, t("Cancel")),
      h("button.button.primary", { type: "submit" }, t("Rename"))));
    const dialog = openDialog({ title: t("Rename “{batch}”", { batch: ctx.batch }), size: "s", body: form });
    text.focus();
    text.select();
  };

  /** Change a batch's search, as text: its folder, its sites and its files stay. */
  const changeSearch = async (ctx) => {
    let info;
    try { info = await app.api.op("profile", { db: db(), name: selected }); } catch (err) {
      app.toast(err.message, "error");
      return;
    }
    const own = info.own?.[ctx.batch];
    if (own == null) {
      app.toast(t("The search bar cannot show this batch's search. Edit the collection's file instead."), "error");
      return;
    }
    const text = h("input.input.syntax", { value: own, "aria-label": t("Search"), spellcheck: false,
      placeholder: "forest -night score:>=50" }); // i18n: code
    const status = h("p.error", { "aria-live": "polite", hidden: true });
    const say = (message) => { status.textContent = message; status.hidden = !message; };
    const form = h("form.stack", {
      onsubmit: async (event) => {
        event.preventDefault();
        try {
          const parsed = await app.api.op("parse", { db: db(), text: text.value });
          const wrong = (parsed.problems || []).filter((p) => p.severity === "error");
          if (wrong.length) {
            say(wrong.map((p) => (p.term ? `${p.term}: ${p.message}` : p.message)).join(" "));
            return;
          }
          await app.api.op("profile_set_batch_query", { db: db(), profile: selected, batch: ctx.batch, query: parsed.query });
          dialog.close();
          app.toast(t("{batch} searches for that from now on.", { batch: ctx.batch }), "ok");
          drawDetail();
        } catch (err) { say(err.message); }
      },
    }, h("div.field", h("label.field-label", t("Search")), text),
    info.shared ? h("p.field-help", t("Every batch of this collection also uses “{text}”.", { text: info.shared })) : null,
    h("p.field-help", t("Written as in the search bar. To try it first, Open the batch in the Workbench.")),
    status,
    h("div.button-row", h("button.button", { type: "button", onclick: () => dialog.close() }, t("Cancel")),
      h("button.button.primary", { type: "submit" }, t("Use this search"))));
    const dialog = openDialog({ title: t("Search of “{batch}”", { batch: ctx.batch }), size: "m", body: form });
    text.focus();
  };

  const openBatch = (ctx) => {
    app.qc.setText(ctx.text, { now: true });
    app.emit("show-screen", "workbench");
  };
  /** Remove a batch, with Undo: the collection as it was is kept until the toast goes. */
  const removeBatch = async (ctx) => {
    const name = selected, at = db();
    try {
      const before = (await app.api.op("profile", { db: db(), name })).profile;
      await app.api.op("profile_remove_batch", { db: db(), profile: name, batch: ctx.batch });
      app.toast(t("Removed {batch}.", { batch: ctx.batch }), "ok", { label: t("Undo"), undoes: true, run: async () => {
        await app.api.op("profile_save", { db: at, name, profile: before });
        drawList();
        drawDetail();
      } });
      drawList();
      drawDetail();
    } catch (err) { app.toast(err.message, "error"); }
  };

  const offs = [
    app.on("collections-changed", () => { drawList(); drawDetail(); }),
    app.on("batch-open", openBatch), app.on("batch-remove", removeBatch),
    app.on("batch-folder", chooseFolder), app.on("batch-reveal", (ctx) => revealProfile(ctx.batch)),
    app.on("batch-search", changeSearch), app.on("batch-rename", renameBatch),
    app.on("collection-delete", deleteCollection),
    app.store.on("db", drawList),
  ];
  return {
    show() { drawList(); drawDetail(); },
    destroy() { offs.forEach((off) => off()); },
  };
}

/** Why a batch can't be renamed now, or null: a job, running or waiting its turn, works in
 * its collection's folder. It goes on by the names it started with, and the batch would lose
 * the folder it saves into. (A database's own jobs save no posts.) */
export function whyNotRenamed(jobs, folder) {
  const working = (jobs || []).some((j) => ["queued", "running"].includes(j.state) && j.folder && folder
    && !j.operation?.startsWith("database_") && samePath(j.folder, folder));
  return working ? t("A job is working in this collection's folder. Rename the batch once it has finished.") : null;
}

/** The folders Change the folder offers a batch, as [dest, label] pairs ("" is its own),
 * and the one it saves into now. A batch can save into a folder none of the others is: one
 * kept by a rename (as another batch saved there too) or written by hand.
 * That folder comes first and is chosen, so the dialog never shows another as current,
 * and keeping it as it is moves nothing. */
export function folderChoices(batches, batch) {
  const own = batches[batch]?.dest || "";
  const current = own === batch ? "" : own;
  const folders = new Map([["", t("Its own ({batch})", { batch })], [".", t("The collection's folder itself")]]);
  for (const [name, b] of Object.entries(batches)) {
    if (name !== batch) folders.set(b.dest || name, t("Shared with {name} ({folder})", { name, folder: b.dest || name }));
  }
  const listed = [...folders];
  return {
    folders: folders.has(current) ? listed : [[current, t("Its current folder ({folder})", { folder: current })], ...listed],
    current,
  };
}
