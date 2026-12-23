
import { t } from "./i18n.js";// The one way the page talks to the server: operations by name, JSON in and out,
// and a websocket of job messages. Everything else in the front end goes through here.

const TOKEN = document.querySelector('meta[name="boorulab-token"]')?.content ?? "";
/** The language answers are wanted in (core/i18n.js sets it at boot). */
let language = "";
export function setLanguage(code) { language = code || ""; }

/** An operation failed: `payload` is the server's error (type, message, field_path). */
export class ApiError extends Error {
  constructor(payload, status) {
    super(payload?.message || t("The request failed ({status}).", { status }));
    this.payload = payload || {};
    this.status = status;
  }
  get fieldPath() { return this.payload.field_path || this.payload.errors?.[0]?.field_path || []; }
}

/**
 * Run an operation. A job operation resolves to its job; watch it with `events`.
 * `channel` names what the call is for ("count", "page"…): the server runs calls
 * that scan posts one at a time, and drops a queued one when a newer call on the same
 * channel arrives (it rejects with status 409, which callers already ignore as stale).
 * @param {string} name
 * @param {object} [payload]
 * `urgent` puts it ahead of the scans already waiting: for what someone just opened.
 * @param {{signal?: AbortSignal, channel?: string, urgent?: boolean}} [options]
 */
export async function op(name, payload = {}, { signal, channel, urgent } = {}) {
  const headers = { "Content-Type": "application/json", "X-BooruLab-Token": TOKEN };
  if (channel) headers["X-BooruLab-Channel"] = channel;
  if (urgent) headers["X-BooruLab-Priority"] = "high";
  if (language) headers["X-BooruLab-Lang"] = language;
  waiting(1);
  try {
    const response = await fetch(`/api/op/${encodeURIComponent(name)}`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
      signal,
    });
    let body = null;
    try { body = await response.json(); } catch { body = null; }
    if (!response.ok) throw new ApiError(body, response.status);
    return body;
  } finally {
    waiting(-1);
  }
}

// Calls in flight: the line at the top of the window shows while any lasts longer
// than a blink, so a wait is never invisible.
let inFlight = 0;
let shown = null;
function waiting(delta) {
  inFlight += delta;
  if (inFlight > 0 && !shown) {
    shown = setTimeout(() => document.body.classList.add("is-fetching"), 150);
  } else if (inFlight === 0) {
    clearTimeout(shown);
    shown = null;
    document.body.classList.remove("is-fetching");
  }
}

/**
 * Job messages from the server, as they happen. Reconnects after a drop.
 * @param {(message: object) => void} onMessage
 * @param {(connected: boolean) => void} [onState]
 */
export function events(onMessage, onState = () => {}) {
  let socket = null;
  let wait = 500;
  let stopped = false;
  const connect = () => {
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    socket = new WebSocket(`${scheme}://${location.host}/api/events?token=${encodeURIComponent(TOKEN)}`); // i18n: code
    socket.onopen = () => { wait = 500; onState(true); };
    socket.onmessage = (event) => {
      try { onMessage(JSON.parse(event.data)); } catch (err) { console.error(err); }
    };
    socket.onclose = () => {
      onState(false);
      if (!stopped) setTimeout(connect, wait = Math.min(wait * 2, 8000));
    };
  };
  connect();
  return () => { stopped = true; socket?.close(); };
}
