// The History screen: the record each save keeps of what it wanted and what landed,
// folder by folder. Any of it -- what was saved, what never landed -- can become a post
// list to search or leave out, and a folder's record can be forgotten so its posts are
// fetched again.

import { h, num, fill } from "./core/dom.js";
import { openDialog, confirmDialog } from "./core/dialog.js";
import { loadingBar, setLoading, when } from "./workbench/panels.js";
import { listTerm } from "./workbench/lists.js";
import { databasePicker } from "./workbench/sites.js";
import { inlineItems } from "./core/menu.js";

import { N_, t, tn } from "./core/i18n.js";
const WHICH = { obtained: N_("Put what was saved into a post list."),
  unobtained: N_("Put what never landed into a post list."),
  selected: N_("Put everything it wanted into a post list.") };
const seconds = (iso) => (iso ? Date.parse(`${iso}Z`) / 1000 : 0);

export function historyScreen(container, app) {
  const listBody = h("div");
  const detailBody = h("div");
  const list = h("nav.master-list", { "aria-label": t("Records") }, loadingBar(), databasePicker(app, { live: false }), listBody);
  const detail = h("section.master-detail", { "aria-live": "polite" }, loadingBar(), detailBody);
  container.append(h("div.master", list, detail));
  let records = [];
  let selected = null;

  const load = async () => {
    setLoading(list, true);
    try { records = await app.api.op("histories", { db: app.store.get("db") }); } catch (err) {
      fill(listBody, h("p.error", err.message));
      return;
    } finally { setLoading(list, false); }
    if (!records.some((r) => r.name === selected)) selected = records[0]?.name ?? null;
    drawList();
    drawDetail();
  };

  const drawList = () => fill(listBody, h("h2.screen-title", t("History")),
    records.length ? null : h("p.muted", t("Nothing saved yet. Each save keeps a record here of what it wanted and what landed.")),
    h("ul.plain.master-items", records.map((r) => h("li", h("button.master-item", { type: "button",
      "aria-current": String(r.name === selected), onclick: () => { selected = r.name; drawList(); drawDetail(); } },
    h("span.master-name", r.name),
    h("span.muted", r.last ? tn("{n} saved, last {when}", "{n} saved, last {when}", r.obtained, { when: when(seconds(r.last)) })
      : tn("{n} saved", "{n} saved", r.obtained)))))));

  const drawDetail = () => {
    const r = records.find((x) => x.name === selected);
    if (!r) { fill(detailBody, h("div.empty", h("p", t("No records yet.")))); return; }
    const heads = [t("Folder"), t("Wanted"), t("Saved"), t("Never landed"), t("First"), t("Last"), ""];
    // Each figure keeps its heading, to show beside it where the row is stacked.
    const label = (i) => ({ label: heads[i] });
    fill(detailBody,
      h("header.detail-head", h("div.detail-title", h("h2.screen-title", r.name),
        h("div.button-row", h("button.button", { type: "button", onclick: () => forget(r.name, null),
          "data-tip": t("Forget this whole record: every post in it counts as never saved.") }, t("Forget all…")))),
      h("p.muted", t("The record a save keeps: posts are left out of later saves into the same folder once they landed."))),
      h("table.table.stacks.history-runs",
        h("thead", h("tr", heads.map((head, i) => h(i >= 1 && i <= 3 ? "th.num" : "th", { scope: "col" }, head)))),
        h("tbody", r.runs.map((run) => h("tr", { dataset: { context: "ledger-run", name: r.name, run: run.run } },
          h("td", h("code", run.run)), h("td.num", { dataset: label(1) }, num(run.selected)),
          h("td.num", { dataset: label(2) }, num(run.obtained)),
          h("td.num", { class: run.unobtained ? "warn-text" : undefined, dataset: label(3),
            "data-tip": run.failed ? t("{n} failed or were missing from the site.", { n: num(run.failed) }) : undefined }, num(run.unobtained)),
          h("td", { dataset: label(4) }, when(seconds(run.first))), h("td", { dataset: label(5) }, when(seconds(run.last))),
          h("td.row-actions",
            // What extensions offer for a folder, beside the app's own.
            inlineItems(app, "ledger-run", { name: r.name, run: run.run }, (item) => h("button.link-button",
              { type: "button", onclick: item.run, "data-tip": item.help }, item.label)),
            h("button.link-button", { type: "button", onclick: () => toList(r.name, run.run, "obtained"),
              "data-tip": t("Put the posts saved here in a post list, to search them or leave them out.") }, t("Search saved")),
            run.unobtained ? h("button.link-button", { type: "button", onclick: () => toList(r.name, run.run, "unobtained"),
              "data-tip": t("The posts that never landed, as a post list: search them to try again.") }, t("Never landed")) : null,
            h("button.mini", { type: "button", "aria-label": t("Forget the record of {folder}", { folder: run.run }),
              "data-tip": t("Forget this folder's record: its posts count as never saved."),
              onclick: () => forget(r.name, run.run) }, "×")))))));
  };

  const toList = (name, run, which) => {
    const listName = h("input.input", { value: which === "obtained" ? t("{name} saved", { name }) : which === "unobtained"
      ? t("{name} missing", { name }) : t("{name} wanted", { name }),
      "aria-label": t("List name"), maxlength: 80, required: true });
    const search = h("input", { type: "checkbox", checked: true });
    let dialog = null;
    const form = h("form.stack", { onsubmit: async (event) => {
      event.preventDefault();
      try {
        const r = await app.api.op("history_list", { db: app.store.get("db"), name, run, which, list: listName.value.trim() });
        dialog.close();
        app.emit("lists-changed");
        app.toast(tn("{n} post in {list}.", "{n} posts in {list}.", r.added, { list: r.list }), "ok");
        if (search.checked) {
          app.qc.setText(listTerm(r.list), { now: true });
          app.emit("show-screen", "workbench");
        }
      } catch (err) { app.toast(err.message, "error"); }
    } }, h("p", t(WHICH[which])),
    h("div.field", h("label.field-label", { "data-tip": t("An existing list gets these added to it.") }, t("List")), listName),
    h("label.check", search, t(" Then search it in the Workbench")),
    h("div.button-row", h("button.button.primary", { type: "submit" }, t("Make the list"))));
    dialog = openDialog({ title: t("A post list from the record"), size: "s", body: form });
  };

  const forget = async (name, run) => {
    const ok = await confirmDialog({ title: run ? t("Forget this folder's record?") : t("Forget the record “{name}”?", { name }),
      confirm: t("Forget"), body: t("Its posts count as never saved, so the next save there fetches them again. " +
        "No file is deleted.") });
    if (!ok) return;
    try {
      const r = await app.api.op("history_forget", { db: app.store.get("db"), name, run });
      app.toast(tn("Forgot {n} entry.", "Forgot {n} entries.", r.forgotten), "ok");
      load();
    } catch (err) { app.toast(err.message, "error"); }
  };

  // A save that finishes adds to a record: read them again if this screen is showing.
  let finished = -1;
  const offs = [
    app.store.on("db", load),
    app.on("ledger-list", (ctx) => toList(ctx.name, ctx.run, ctx.which)),
    app.on("ledger-forget", (ctx) => forget(ctx.name, ctx.run)),
    app.store.on("jobs", (state) => {
      const done = (state.jobs || []).filter((j) => j.state !== "running" && j.state !== "queued").length;
      if (done !== finished) {
        finished = done;
        if (!container.hidden) load();
      }
    }),
  ];
  return {
    show: load,
    destroy() { offs.forEach((off) => off()); },
  };
}
