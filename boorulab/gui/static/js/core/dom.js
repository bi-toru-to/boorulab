// Small DOM helpers. Elements are built with h(), never from HTML strings, so text
// from a database (tag names, sources) can never become markup.

import { currentLang } from "./i18n.js";

/**
 * h("button.primary", {onclick, "data-tip": "…"}, "Save")
 * @param {string} spec tag name with optional .classes and #id
 * @param {object|null} [props] attributes, `on*` listeners, `style` object, `dataset`
 * @param {...(Node|string|number|null|false|Array)} children
 * @returns {HTMLElement}
 */
// Attributes that are on unless set to false: for them false is a value, where for any
// other prop (disabled, hidden) false means "leave it out".
const OFF_WHEN_FALSE = new Set(["spellcheck", "draggable"]);

export function h(spec, props, ...children) {
  const [, tag = "div", rest = ""] = spec.match(/^([a-z0-9-]*)(.*)$/i) || [];
  const el = document.createElement(tag || "div");
  for (const part of rest.match(/[.#][^.#]+/g) || []) {
    if (part[0] === ".") el.classList.add(part.slice(1));
    else el.id = part.slice(1);
  }
  if (props && (typeof props !== "object" || props instanceof Node || Array.isArray(props))) {
    children.unshift(props);
    props = null;
  }
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || (value === false && !OFF_WHEN_FALSE.has(key))) continue;
    if (key.startsWith("on") && typeof value === "function") {
      el.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (key === "style" && typeof value === "object") {
      for (const [name, v] of Object.entries(value)) el.style.setProperty(name, v);
    } else if (key === "dataset") {
      Object.assign(el.dataset, value);
    } else if (key === "class") {
      el.className += (el.className ? " " : "") + value;
    } else if (key in el && typeof value !== "string") {
      el[key] = value;
    } else {
      el.setAttribute(key, value === true ? "" : String(value));
    }
  }
  append(el, children);
  return el;
}

export function append(el, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

/** Replace an element's content; arrays of children are flattened, as in h(). */
export function fill(el, ...children) {
  return append(clear(el), children);
}

export function clear(el) {
  while (el.firstChild) el.firstChild.remove();
  return el;
}

// Numbers and dates in the language in use: made once per language.
const formats = new Map();
/** An Intl formatter for the language in use: kind "number", "compact", "decimal",
 * "date", "time" or "datetime". */
export function format(kind) {
  const key = `${currentLang()} ${kind}`;
  if (!formats.has(key)) {
    const lang = currentLang();
    formats.set(key, {
      number: () => new Intl.NumberFormat(lang),
      compact: () => new Intl.NumberFormat(lang, { notation: "compact", maximumFractionDigits: 1 }),
      decimal: () => new Intl.NumberFormat(lang, { maximumFractionDigits: 1 }),
      date: () => new Intl.DateTimeFormat(lang, { dateStyle: "medium" }),
      time: () => new Intl.DateTimeFormat(lang, { hour: "2-digit", minute: "2-digit" }),
      datetime: () => new Intl.DateTimeFormat(lang, { month: "short", day: "numeric", hour: "2-digit",
        minute: "2-digit" }),
    }[kind]());
  }
  return formats.get(key);
}

/** 5937820 -> "5,937,820" */
export function num(n) {
  return n === null || n === undefined ? "–" : format("number").format(n);
}

/** 5937820 -> "5.9 M" in English; another language's own short form ("594万", "5,9 млн"). */
export function short(n) {
  if (n === null || n === undefined) return "–";
  const abs = Math.abs(n);
  if (currentLang() !== "en") return abs >= 1e4 ? format("compact").format(n) : num(n);
  if (abs >= 1e9) return `${(n / 1e9).toFixed(1)} B`;
  if (abs >= 1e6) return `${(n / 1e6).toFixed(1)} M`;
  if (abs >= 1e4) return `${Math.round(n / 1e3)} k`;
  return num(n);
}

/** bytes -> "1.4 GB" (the number written as the language writes it). */
export function bytes(n) {
  if (n === null || n === undefined) return "–";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1000 && i < units.length - 1) { v /= 1000; i += 1; }
  return `${format("decimal").format(v >= 100 || i === 0 ? Math.round(v) : Math.round(v * 10) / 10)} ${units[i]}`;
}

export function debounce(fn, ms) {
  let timer = null;
  const wrapped = (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
  wrapped.cancel = () => clearTimeout(timer);
  return wrapped;
}

let ids = 0;
export function uid(prefix = "bl") {
  ids += 1;
  return `${prefix}-${ids}`;
}

/** Copy text to the clipboard; resolves to whether it worked. */
export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}
