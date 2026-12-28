// A Mac's Option key in ComfyUI's page. ComfyUI matches its shortcuts by the character a key
// types, and with Option (Alt) held a Mac's key types another one: Option+B is "∫". No page, no
// ComfyUI: the tests (tests/js/comfyui_keys.test.mjs) run this very code.

const onMac = () => /^(Mac|iP)/.test(globalThis.navigator?.platform || "");

/** A key pressed with Alt, as this computer's menus write it: "Alt+B", or "⌥B" on a Mac. */
export const altKey = (key) => (onMac() ? `⌥${key === "Enter" ? "↩" : key}` : `Alt+${key}`);

/** Whether this is a Mac's Option+B with the letter lost. keyCode has the letter printed on the
 * key, whatever the layout. Where it has none (229: an accent waiting for its letter) or may have
 * the code of the sign Option types (a Croatian Option+B is "{"), the key is known by its place on
 * a US keyboard. */
function isLostOptionB(event) {
  if (!event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || !onMac()) return false;
  if (/^[a-z]$/i.test(event.key)) return false;
  if (event.keyCode === 66) return true;
  return event.code === "KeyB" && (!event.keyCode || event.keyCode === 229 || /^[!-~]$/.test(event.key));
}

/** Hand a Mac's Option+B on as the Alt+B that ComfyUI looks for, so that it runs whatever
 * ComfyUI has under Alt+B: BooruLab's sidebar, unless its settings say otherwise. In a text box
 * Option types. For the window's keydown, before ComfyUI's own listener. */
export function passOptionB(event) {
  if (!isLostOptionB(event)) return;
  const [target] = event.composedPath();
  if (target.closest?.("input, textarea, select, [contenteditable]")) return;
  const hand = (type) => target.dispatchEvent(new KeyboardEvent(type, { key: "b", code: event.code, altKey: true,
    repeat: type === "keydown" && event.repeat, bubbles: true, cancelable: true, composed: true }));
  const left = hand("keydown");
  hand("keyup"); // the real one says "∫": a pack that keeps count of the keys held would take B for one
  if (left) return; // nothing there under Alt+B: the key goes on as it came
  event.preventDefault();
  event.stopImmediatePropagation();
}
