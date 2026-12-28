// ComfyUI matches a shortcut by the character its key types, and a Mac's Option+B types "∫": the
// pack's Alt+B did nothing there. It is handed on as ComfyUI looks for it, outside a text box.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { altKey, passOptionB } from "../../comfyui/web/boorulab_keys.js";

globalThis.KeyboardEvent = class extends Event {
  constructor(type, { key, code = "", keyCode = 0, repeat = false, altKey: alt = false, ctrlKey = false, metaKey = false,
    shiftKey = false, ...init }) {
    super(type, init);
    Object.assign(this, { key, code, keyCode, repeat, altKey: alt, ctrlKey, metaKey, shiftKey });
  }
};

let held; // the keys that are down, for whoever in the page keeps count of them

/** ComfyUI's page, its shortcuts matched as ComfyUI does (its KeyComboImpl). `press` gives which
 * of its commands ran, and whether the key was left to the browser. */
function comfy({ platform = "MacIntel", bound = { "B:false:true:false": "BooruLab" }, inside = null } = {}) {
  Object.defineProperty(globalThis, "navigator", { value: { platform }, configurable: true });
  const page = Object.assign(new EventTarget(), { closest: (selector) => (inside && selector.includes(inside) ? page : null) });
  const ran = [];
  page.addEventListener("keydown", passOptionB);
  held = new Set();
  page.addEventListener("keydown", (event) => held.add(event.key));
  page.addEventListener("keyup", (event) => held.delete(event.key));
  page.addEventListener("keydown", (event) => {
    const combo = [event.key.toUpperCase(), event.ctrlKey || event.metaKey, event.altKey, event.shiftKey].join(":");
    if (!bound[combo]) return;
    event.preventDefault();
    ran.push(bound[combo]);
  });
  return (key, code, keyCode, mods = {}) => {
    ran.length = 0;
    const left = page.dispatchEvent(new KeyboardEvent("keydown", { key, code, keyCode, altKey: true, cancelable: true, ...mods }));
    page.dispatchEvent(new KeyboardEvent("keyup", { key, code, keyCode, altKey: true, ...mods }));
    return [...ran, ...(left ? ["left to the browser"] : [])];
  };
}

test("a Mac's Option+B does what ComfyUI has under Alt+B, on any keyboard", () => {
  const press = comfy();
  assert.deepEqual(press("∫", "KeyB", 66), ["BooruLab"]);
  assert.deepEqual(press("ß", "KeyB", 66), ["BooruLab"], "a French one");
  assert.deepEqual(press("∫", "KeyN", 66), ["BooruLab"], "Dvorak, where B is elsewhere");
  assert.deepEqual(press("Dead", "KeyB", 229), ["BooruLab"], "an accent that waits for its letter");
  assert.deepEqual(press("{", "KeyB", 219), ["BooruLab"], "a Croatian one: Safari and Chrome give the code of the {");
  assert.deepEqual(press("b", "KeyB", 66), ["BooruLab"], "a layout whose Option types nothing");
});

test("the key handed on is let go of too", () => {
  for (const bound of [undefined, {}]) { // whether or not anything takes it
    comfy({ bound })("∫", "KeyB", 66);
    assert.deepEqual([...held], [], "another pack that keeps count of the keys held would take B for one");
  }
});

test("no other key is taken for it", () => {
  const press = comfy();
  assert.deepEqual(press("≈", "KeyB", 88), ["left to the browser"], "Dvorak's X, where B is on a US keyboard");
  assert.deepEqual(press("ç", "KeyC", 67), ["left to the browser"]);
  assert.deepEqual(press("{", "Digit5", 219), ["left to the browser"], "the same sign on a French 5");
  for (const mod of ["metaKey", "ctrlKey", "shiftKey"]) {
    assert.deepEqual(press("∫", "KeyB", 66, { [mod]: true }), ["left to the browser"], mod);
  }
});

test("in a text box Option types", () => {
  for (const inside of ["input", "textarea", "select", "[contenteditable]"]) {
    assert.deepEqual(comfy({ inside })("∫", "KeyB", 66), ["left to the browser"], inside);
  }
});

test("what ComfyUI's settings say of the keys stands", () => {
  const OPTION_B = "∫:false:true:false";
  assert.deepEqual(comfy({ bound: {} })("∫", "KeyB", 66), ["left to the browser"], "Alt+B taken away");
  assert.deepEqual(comfy({ bound: { "B:false:true:false": "Other" } })("∫", "KeyB", 66), ["Other"], "or given to another");
  assert.deepEqual(comfy({ bound: { [OPTION_B]: "Mine" } })("∫", "KeyB", 66), ["Mine"], "a key set by pressing it");
  const both = { "B:false:true:false": "BooruLab", [OPTION_B]: "BooruLab" };
  assert.deepEqual(comfy({ bound: both })("∫", "KeyB", 66), ["BooruLab"], "set beside Alt+B, still once");
});

test("elsewhere a key is what it types", () => {
  const press = comfy({ platform: "Win32" });
  assert.deepEqual(press("b", "KeyB", 66), ["BooruLab"]);
  assert.deepEqual(press("∫", "KeyB", 66), ["left to the browser"]);
});

test("the keys are written as the computer's own menus write them", () => {
  for (const [platform, ...shown] of [["MacIntel", "⌥B", "⌥↓", "⌥↩"], ["Win32", "Alt+B", "Alt+↓", "Alt+Enter"]]) {
    comfy({ platform });
    assert.deepEqual(["B", "↓", "Enter"].map(altKey), shown);
  }
  // The page script hears the key before ComfyUI does, and writes no key of its own.
  const source = readFileSync(new URL("../../comfyui/web/boorulab.js", import.meta.url), "utf8");
  assert.match(source, /window\.addEventListener\("keydown", passOptionB, true\);/);
  assert.equal(source.match(/^(?!\s*(\*|\/\/)).*Alt\+/gm), null, "a key in a text goes through altKey()");
});
