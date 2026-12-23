// Help > Update BooruLab: whether a newer BooruLab is out, and for the portable zip,
// updating it in place. Nothing is asked of GitHub until this opens. The portable zip
// updates in two steps: the new version is downloaded and checked beside this one, then
// BooruLab closes and update.bat puts it in place and starts it again -- what BooruLab
// keeps (settings, keys, collections, databases) is elsewhere and stays as it is. Any
// other install updates as it was installed; this says how.

import { h, fill } from "./core/dom.js";
import { openDialog } from "./core/dialog.js";
import { t } from "./core/i18n.js";

const POLL = 500;

export function openUpdate(app) {
  const body = h("div.stack", h("p.muted", t("Asking GitHub for the latest release…")));
  const dialog = openDialog({ title: t("Update BooruLab"), size: "s", body });
  const show = (...parts) => fill(body, ...parts);

  const restart = async () => {
    try {
      await app.api.op("update_finish", {});
      show(h("p", t("BooruLab is closing to update. It opens again in a new window when it's done, and you can close this page.")));
    } catch (err) { show(h("p.error", err.message)); }
  };

  const download = async (found) => {
    const bar = h("progress", { max: 100, "aria-label": t("Downloaded") });
    const line = h("p.muted", t("Downloading BooruLab {version}…", { version: found.latest }));
    show(line, bar);
    try {
      const job = await app.api.op("update_stage", {});
      app.emit("job-started", job);
      for (;;) {
        const now = await app.api.op("job", { id: job.id });
        const p = now.progress;
        if (p?.total) bar.value = Math.round((100 * p.done) / p.total);
        if (!["queued", "running"].includes(now.state)) {
          if (now.state !== "done") { show(h("p.error", now.error?.message || t("The download stopped. Nothing was changed."))); return; }
          break;
        }
        await new Promise((resolve) => { setTimeout(resolve, POLL); });
      }
      ready(found.latest);
    } catch (err) { show(h("p.error", err.message)); }
  };

  const ready = (version) => show(
    h("p", t("BooruLab {version} is downloaded and checked.", { version })),
    h("p.field-help", t("To finish, BooruLab closes, update.bat puts the new version in its folder, and BooruLab opens " +
      "again. If the new one doesn't start, the one you have now is put back.")),
    h("div.button-row", h("button.button.primary", { type: "button", onclick: restart }, t("Restart and update")),
      h("button.button", { type: "button", onclick: () => dialog.close() }, t("Later"))));

  (async () => {
    try {
      const found = await app.api.op("update_check", {});
      const page = found.page ? h("a", { href: found.page, target: "_blank", rel: "noopener noreferrer" }, t("What's new")) : null;
      const versions = h("p", t("This BooruLab: {current}. The latest: {latest}.", found));
      if (!found.newer) { show(versions, h("p", t("You have the latest."))); return; }
      if (found.portable && found.staged === found.latest) { ready(found.latest); return; }
      if (found.can_update) {
        show(versions, h("p", page),
          h("p.field-help", t("About 100 MB is downloaded and checked against the release's checksums. Your settings, " +
            "keys, collections and databases are kept.")),
          h("div.button-row", h("button.button.primary", { type: "button", onclick: () => download(found) }, t("Download and update"))));
        return;
      }
      show(versions, h("p", page),
        h("p", t("Update it as you installed it. In the boorulab folder:")),
        h("pre.copy-preview", (found.commands || []).join("\n")),
        h("p.field-help", t("The second line for pipx, the third for uv.")));
    } catch (err) { show(h("p.error", err.message)); }
  })();
}
