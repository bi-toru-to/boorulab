// BooruLab's tab in ComfyUI's sidebar: the app in a frame, or, where ComfyUI's page may not show
// it (--offline), why not, and a button that opens it in a browser tab. And its jobs, in the bottom
// panel. This runs the pack's own page script, with stand-ins for ComfyUI's page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { setImmediate } from "node:timers";

class FakeNode extends EventTarget {
  constructor(tag) {
    super();
    Object.assign(this, { tag, children: [], className: "", textContent: "", isConnected: true, dataset: {}, classList: { add() {} } });
  }
  append(...nodes) { this.children.push(...nodes.map((n) => (typeof n === "string" ? Object.assign(new FakeNode("#text"), { textContent: n }) : n))); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  find(tag) { return this.children.map((c) => (c.tag === tag ? c : c.find(tag))).find(Boolean) ?? null; }
  /** Its words, and what a button in it says in brackets. */
  get text() { const all = this.textContent + this.children.map((c) => c.text).join(""); return this.tag === "button" ? ` [${all}]` : all; }
}
const APP = "http://127.0.0.1:8621";
const page = Object.assign(new FakeNode("document"), {
  head: new FakeNode("head"), body: new FakeNode("body"), createElement: (tag) => new FakeNode(tag) });
let opened = [], toasts = [], asked = [], answer;
Object.assign(globalThis, {
  document: page, window: Object.assign(new EventTarget(), { open: (...args) => open(...args) }),
  location: { origin: "http://127.0.0.1:8188" }, requestAnimationFrame() {},
});
let extension, tab;
globalThis.comfy = {
  app: { registerExtension: (it) => { extension = it; },
    extensionManager: { registerSidebarTab: (it) => { tab = it; }, toast: { add: (it) => toasts.push(it) } } },
  api: { addEventListener() {}, fetchApi: async (path, { body } = {}) => {
    asked.push([path, JSON.parse(body)]);
    return { ok: answer.ok ?? true, json: async () => answer };
  } },
};
registerHooks({ resolve: (name, context, next) => {
  const [, it] = /^\.\.\/\.\.\/scripts\/(app|api)\.js$/.exec(name) ?? [];
  return it ? { url: `data:text/javascript,export const ${it} = comfy.${it}`, shortCircuit: true } : next(name, context);
} });
await import("../../comfyui/web/boorulab.js");
extension.setup();

const settled = () => new Promise((done) => { setImmediate(done); });
/** A browser's tab; `now` is what had been asked of ComfyUI when it was opened. */
function open(url) {
  const it = { url, now: asked.length, document: { body: new FakeNode("body") }, close: () => { it.url = "closed"; },
    location: { replace: (to) => { it.url = to; } } };
  opened.push(it);
  return it;
}
/** The tab opened for the first time, with BooruLab running: what is laid over it. */
async function openTab() {
  opened = []; toasts = []; asked = []; answer = { url: `${APP}/` };
  tab.render(new FakeNode("div"));
  extension.commands.find((c) => c.id === "BooruLab.ReloadSidebar").function(); // nothing left of the test before
  await settled();
  return page.body.children[0];
}
/** The browser refuses something, by the page's policy; by --offline's, BooruLab's frame. */
const refuse = (what = {}) => page.dispatchEvent(Object.assign(new Event("securitypolicyviolation"),
  { effectiveDirective: "frame-src", blockedURI: APP, disposition: "enforce", ...what }));

test("with --offline the tab says why it is empty, and stays so", async () => {
  const layer = await openTab();
  assert.equal(layer.find("iframe").src, `${APP}/?embed=http%3A%2F%2F127.0.0.1%3A8188`);
  refuse();
  assert.equal(layer.find("iframe"), null);
  assert.match(layer.text, /^ComfyUI was started with --offline .*--disable-api-nodes.* BooruLab inside it\. \[Open BooruLab in a browser tab\]$/);
  tab.render(new FakeNode("div")); // closed, and opened again
  await settled();
  assert.match(layer.text, /--offline/);
});

test("its button opens the app in a browser tab, started again if it has stopped", async () => {
  const layer = await openTab();
  refuse();
  asked = [];
  answer = { url: "http://127.0.0.1:8622/" }; // the port it had is taken by now
  layer.find("button").dispatchEvent(new Event("click"));
  assert.deepEqual(opened.map((it) => [it.now, it.document.body.text]), [[0, "Starting BooruLab…"]],
    "at once: a browser blocks a tab opened after a wait");
  await settled();
  assert.deepEqual(asked, [["/boorulab/connect", { origin: "http://127.0.0.1:8188" }]]);
  assert.deepEqual(opened.map(({ url }) => url), ["http://127.0.0.1:8622/"]);
});

test("a BooruLab that can't start again leaves no empty browser tab, and says why", async () => {
  const layer = await openTab();
  refuse();
  answer = { ok: false, message: "BooruLab is not installed" };
  layer.find("button").dispatchEvent(new Event("click"));
  await settled();
  assert.deepEqual(opened.map(({ url }) => url), ["closed"]);
  assert.deepEqual(toasts.map((t) => [t.severity, t.detail]), [["error", "BooruLab could not start: BooruLab is not installed"]]);
  assert.ok(layer.find("button"), "to try again");
});

test("ComfyUI's desktop app hands the browser the address, and no empty tab before it", async () => {
  const layer = await openTab();
  refuse();
  const { open: usual } = window;
  window.open = (url) => { opened.push(url); return null; };
  for (const mark of ["electronAPI", "__comfyDesktop2"]) { // the first desktop app's, and the newer one's
    opened = []; toasts = [];
    window[mark] = {};
    layer.find("button").dispatchEvent(new Event("click"));
    assert.deepEqual(toasts.map((t) => t.detail), ["Opening BooruLab in your browser…"], "said at once");
    await settled();
    delete window[mark];
    assert.deepEqual(opened, [`${APP}/`], mark);
  }
  window.open = usual;
});

test("the app stays when something else is refused, or nothing is", async () => {
  const layer = await openTab();
  for (const what of [{ blockedURI: "https://example.com" }, { blockedURI: `${APP}0` }, { blockedURI: "data" },
    { effectiveDirective: "img-src" }, { disposition: "report" }]) {
    refuse(what);
    assert.ok(layer.find("iframe"), JSON.stringify(what));
  }
  assert.equal(layer.text, "");
});

test("a BooruLab that can't start says why, and tries again", async () => {
  const layer = await openTab();
  answer = { ok: false, message: "it is not installed" };
  extension.commands.find((c) => c.id === "BooruLab.ReloadSidebar").function();
  assert.equal(layer.text, "Starting BooruLab…");
  await settled();
  assert.equal(layer.text, "BooruLab could not start: it is not installed [Try again]");
  answer = { url: `${APP}/` };
  layer.find("button").dispatchEvent(new Event("click"));
  assert.equal(layer.text, "Starting BooruLab…");
  await settled();
  assert.ok(layer.find("iframe"));
});

test("the jobs panel fills each time it is opened, keeps up, and asks no more once it is closed", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const later = async (ms) => { t.mock.timers.tick(ms); await settled(); };
  const job = { id: 1, title: "Save 40 posts", state: "running" };
  asked = []; answer = [job];
  // As ComfyUI does when the bottom panel opens on this tab: handed over first, put in the page then.
  const panel = Object.assign(new FakeNode("div"), { isConnected: false });
  extension.bottomPanelTabs.find((it) => it.id === "boorulab-jobs").render(panel);
  panel.isConnected = true;
  await settled();
  assert.equal(panel.text, "Save 40 postsrunning [Cancel]");
  answer = { ok: false, message: "BooruLab stopped" };
  await later(1500);
  assert.equal(panel.text, "BooruLab stopped");
  answer = [{ ...job, state: "done" }];
  await later(5000);
  assert.equal(panel.text, "Save 40 postsdone");
  panel.isConnected = false;
  await later(5000);
  assert.equal(asked.length, 3);
});
