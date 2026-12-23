// The text work behind BooruLab's part of ComfyUI's page: which word is being typed in a
// search or a prompt, how a checked term reads, how far a job is. No page, no ComfyUI:
// the tests (tests/js/comfyui_text.test.mjs) run this very code.

/** The term being typed in a booru search: whitespace-separated, after any - or ~. */
export function searchWord(value, caret) {
  const start = value.slice(0, caret).search(/\S*$/);
  const text = value.slice(start, caret);
  const prefix = text.match(/^[-~]*/)[0];
  return { start, prefix, needle: text.slice(prefix.length), after: /^\S*/ };
}

/** The tag being typed in a prompt: comma-separated (or after a bracket or |), with its
 * spaces read as underscores; a term with a colon (a weight, a LoRA) is not a tag. */
export function promptWord(value, caret) {
  const start = Math.max(...[",", "\n", "(", "[", "{", "|"].map((c) => value.lastIndexOf(c, caret - 1))) + 1;
  const lead = value.slice(start, caret).match(/^\s*/)[0].length;
  const text = value.slice(start + lead, caret);
  return { start: start + lead, prefix: "", needle: text.includes(":") ? "" : text.trim().replace(/\s+/g, "_"),
    after: /^[^,\n)\]}|]*/ };
}

/** ``value`` with the word at the caret replaced by ``written``: the new text and where
 * the caret goes. What followed the word -- its rest, a space or comma -- is not doubled. */
export function replaceWord(value, caret, word, written) {
  const rest = value.slice(caret).replace(word.after, "").replace(/^[ ,]*/, "");
  const before = value.slice(0, word.start) + written;
  return { value: before + rest, caret: before.length };
}

const PROMPT_WIDGETS = /^(text|prompt|positive|negative|text_[gl]|clip_[gl]|wildcard(_text)?|populated_text)$/i;
const PROMPT_NODES = /prompt|textencode|cliptext|conditioning|wildcard/i;

/** Whether a text box is a prompt: its node gives a conditioning, or its names say so. */
export const isPrompt = (node, widget) => (node.outputs || []).some((o) => o.type === "CONDITIONING")
  || PROMPT_NODES.test(node.comfyClass || node.type || "")
  || PROMPT_WIDGETS.test(widget.name || "");

/** "forrest: alias → forest", "sparkly: unknown (closest: sparkle, sparkles)". */
export function problemLine(term) {
  const means = term.alias_of || term.meant;
  const close = (term.suggestions || []).map((s) => s.name ?? s).join(", ");
  return `${term.text || term.tag}: ${term.problem}${means ? ` → ${means}` : ""}${close ? ` (closest: ${close})` : ""}`;
}

const ACTIVE = new Set(["running", "queued"]);

/** Whether a job is still to finish. */
export const isActive = (job) => ACTIVE.has(job.state);

/** A job for the jobs panel: what to say of its state, and how far it is (0 to 1, or
 * null where that is not known). */
export function jobView(job) {
  const progress = job.progress || {};
  const fraction = isActive(job) && typeof progress.fraction === "number"
    ? Math.min(1, Math.max(0, progress.fraction)) : null;
  let said = job.state;
  if (job.error?.message) said = `${job.state}: ${job.error.message}`;
  else if (job.state === "running" && progress.total) {
    const unit = progress.unit ? ` ${progress.unit}` : "";
    said = `${(progress.done ?? 0).toLocaleString("en")} of ${progress.total.toLocaleString("en")}${unit}`;
  }
  return { said, fraction, detail: isActive(job) ? progress.detail || "" : "" };
}
