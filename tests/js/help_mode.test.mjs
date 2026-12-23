// Help mode's "how to use it" tip goes when help mode does, not seconds later.
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.document = {
  documentElement: { lang: "en" },
  body: { classList: { toggle: () => {} } },
};

const { setHelpMode } = await import("../../boorulab/gui/static/js/core/tooltip.js");

function fakeApp() {
  const shown = [];
  return {
    shown,
    emit: () => {},
    toast(message) {
      const toast = { message, open: true, close() { this.open = false; } };
      shown.push(toast);
      return toast;
    },
  };
}

test("leaving help mode closes its tip at once", () => {
  const app = fakeApp();
  setHelpMode(app, true);
  assert.equal(app.shown.length, 1);
  assert.match(app.shown[0].message, /^Help mode/);
  setHelpMode(app, false);
  assert.equal(app.shown[0].open, false);
  assert.equal(app.helpMode, false);
});

test("turning it on again shows one tip, the old one gone", () => {
  const app = fakeApp();
  setHelpMode(app, true);
  setHelpMode(app, true);
  assert.deepEqual(app.shown.map((toast) => toast.open), [false, true]);
});
