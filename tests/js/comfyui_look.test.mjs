// The ComfyUI pack's node colours and summary line: every node has a role and every role
// a colour, a colour someone chose is kept, and the summary reads on every colour.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { LOOK_COLORS, NODE_ROLES, SUMMARY_COLOR, SUMMARY_WARN_COLOR, SUMMARY_WIDGET, applyLook, fitText, placeOver,
  roleOf, showSummary } from "../../comfyui/web/boorulab_look.js";

const nodesPy = readFileSync(new URL("../../comfyui/nodes.py", import.meta.url), "utf8");
const NODE_IDS = [...nodesPy.matchAll(/node_id="(BooruLab\w+)"/g)].map((m) => m[1]);

test("every node of the pack has a role, and every role a colour pair", () => {
  assert.ok(NODE_IDS.length >= 8);
  assert.deepEqual(Object.keys(NODE_ROLES).sort(), [...NODE_IDS].sort());
  for (const [id, role] of Object.entries(NODE_ROLES)) {
    assert.ok(LOOK_COLORS[role]?.color && LOOK_COLORS[role]?.bgcolor, `${id}: ${role}`);
  }
});

test("a new node takes its role's colour; one already coloured keeps its own", () => {
  const posts = { comfyClass: "BooruLabPosts" };
  assert.equal(applyLook(posts), true);
  assert.deepEqual({ color: posts.color, bgcolor: posts.bgcolor }, LOOK_COLORS.search);
  const byType = { type: "BooruLabSaveCollection" };
  assert.ok(applyLook(byType) && byType.bgcolor === LOOK_COLORS.save.bgcolor);
  const chosen = { comfyClass: "BooruLabPosts", color: "#123456" };
  assert.equal(applyLook(chosen), false);
  assert.deepEqual(chosen, { comfyClass: "BooruLabPosts", color: "#123456" });
  const restored = { comfyClass: "BooruLabLoadImages", bgcolor: "#654321" };
  assert.equal(applyLook(restored), false);
  assert.equal(restored.color, undefined);
});

test("another pack's node is never coloured", () => {
  const other = { comfyClass: "KSampler" };
  assert.equal(applyLook(other), false);
  assert.deepEqual(other, { comfyClass: "KSampler" });
  assert.equal(roleOf(undefined), null);
});

// WCAG contrast of two #rgb or #rrggbb colours.
function contrast(a, b) {
  const luminance = (hex) => {
    let h = hex.replace("#", "");
    if (h.length === 3) h = [...h].map((c) => c + c).join("");
    const [r, g, bl] = [0, 2, 4].map((i) => {
      const c = parseInt(h.slice(i, i + 2), 16) / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
  };
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

test("the summary line reaches 4.5:1 on every node colour", () => {
  for (const [role, { bgcolor }] of Object.entries(LOOK_COLORS)) {
    for (const ink of [SUMMARY_COLOR, SUMMARY_WARN_COLOR]) {
      const ratio = contrast(ink, bgcolor);
      assert.ok(ratio >= 4.5, `${ink} on ${role} ${bgcolor}: ${ratio.toFixed(2)}:1`);
    }
  }
});

/** A node as far as the summary needs one. */
function fakeNode() {
  return {
    widgets: [], size: [300, 100], dirtied: 0,
    addCustomWidget(widget) { this.widgets.push(widget); return widget; },
    computeSize() { return [200, 100 + 22 * this.widgets.length]; },
    setSize(size) { this.size = size; },
    setDirtyCanvas() { this.dirtied += 1; },
  };
}

test("a run's summary is one widget that is never saved, and grows the node once", () => {
  const node = fakeNode();
  showSummary(node, "");
  assert.equal(node.widgets.length, 0, "nothing to say: no line");
  showSummary(node, "8 of 1,204 posts · e621");
  const [widget] = node.widgets;
  assert.equal(widget.name, SUMMARY_WIDGET);
  assert.equal(widget.serialize, false);
  assert.equal(widget.options.serialize, false);
  assert.deepEqual(node.size, [300, 122], "taller for the line, no narrower than chosen");
  showSummary(node, "2 pictures · 1 left out", true);
  assert.equal(node.widgets.length, 1);
  assert.deepEqual([widget.value, widget.warn], ["2 pictures · 1 left out", true]);
  assert.deepEqual(node.size, [300, 122]);
  showSummary(node, "", true);
  assert.deepEqual([widget.value, widget.warn], ["", false]);
});

test("the summary is drawn in its colour, cut to the node's width", () => {
  const node = fakeNode();
  showSummary(node, "a".repeat(100), true);
  const drawn = [];
  const ctx = { save() {}, restore() {}, measureText: (text) => ({ width: text.length * 6 }),
    fillText(text, x, y) { drawn.push({ text, x, y, ink: this.fillStyle }); } };
  node.widgets[0].draw(ctx, node, 150, 40, 22);
  assert.equal(drawn.length, 1);
  assert.ok(drawn[0].text.endsWith("…") && drawn[0].text.length * 6 <= 120);
  assert.equal(drawn[0].ink, SUMMARY_WARN_COLOR);
  assert.equal(fitText(ctx, "short", 120), "short");
});

test("the sidebar's layer is laid over the tab in whole pixels", () => {
  assert.deepEqual(placeOver({ left: 48.4, top: 39.6, width: 420.5, height: 900 }), {
    "--boorulab-layer-left": "48px", "--boorulab-layer-top": "40px",
    "--boorulab-layer-width": "421px", "--boorulab-layer-height": "900px" });
});

test("the app's frame is never put in the tab, which ComfyUI empties when it closes", () => {
  const page = readFileSync(new URL("../../comfyui/web/boorulab.js", import.meta.url), "utf8");
  const drawn = page.slice(page.indexOf("function renderSidebar"), page.indexOf("function reloadSidebar"));
  assert.ok(drawn.length > 200 && !/panel\.(append|replaceChildren|prepend)\(/.test(drawn));
  assert.match(drawn, /if \(shown\.frame\) return;/);
});
