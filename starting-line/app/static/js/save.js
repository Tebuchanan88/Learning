// Debounced autosave with a visible state. One write at a time per key; edits made while a write
// is in flight are sent after it. A failed write stays queued and is retried on the next edit.
import { $ } from "./dom.js";

const pending = new Map();   // key -> { patch, send, timer }
const busy = new Set();
let failed = false;

function show(text, bad) {
  const el = $("save");
  el.textContent = text;
  el.className = bad ? "bad" : "";
}

export function queue(key, patch, send, now = false) {
  const entry = pending.get(key) || { patch: {}, send, timer: 0 };
  entry.patch = { ...entry.patch, ...patch };
  entry.send = send;
  clearTimeout(entry.timer);
  pending.set(key, entry);
  show("Saving…");
  if (now) return flush(key);
  entry.timer = setTimeout(() => flush(key), 800);
  return Promise.resolve();
}

export async function flush(key, opts) {
  const entry = pending.get(key);
  if (!entry || busy.has(key)) return;
  clearTimeout(entry.timer);
  pending.delete(key);
  busy.add(key);
  try {
    await entry.send(entry.patch, opts);
    failed = false;
    if (!pending.size && busy.size === 1) show("Saved");
  } catch (e) {
    failed = true;
    const later = pending.get(key);
    pending.set(key, { patch: { ...entry.patch, ...(later ? later.patch : {}) }, send: later ? later.send : entry.send, timer: 0 });
    show("Not saved: " + (e && e.message ? e.message : "the server did not answer.") + " It will be tried again when you next type.", true);
  }
  busy.delete(key);
  if (pending.has(key) && !failed) flush(key);
}

export function flushAll(opts) { return Promise.all([...pending.keys()].map(k => flush(k, opts))); }
export const unsaved = () => pending.size > 0 || busy.size > 0;
export function clearStatus() { if (!unsaved()) show(""); }
