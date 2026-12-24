// What the interface holds in memory: the route content, the workspace, the PM's answers and seats.
// The server is the record; these copies are updated as the PM types and saved through save.js.
import { get, put } from "./api.js";
import { queue } from "./save.js";

export const S = { content: null, ws: null, answers: {}, seats: {}, settings: null };

export async function loadAll() {
  const [content, ws, answers, seats, settings] = await Promise.all([
    S.content ? Promise.resolve(S.content) : get("/content"), get("/workspace"), get("/answers"), get("/seats"), get("/settings"),
  ]);
  S.content = content; S.ws = ws; S.settings = settings;
  S.answers = Object.fromEntries(answers.answers.map(a => [a.item_id, a]));
  S.seats = Object.fromEntries(seats.seats.map(s => [s.conv_id, s]));
}

export const started = () => !!(S.ws && S.ws.exists && S.ws.route);
export const route = () => started() ? S.content.routes.find(r => r.id === S.ws.route) : null;
export const allItems = (r = route()) => r ? r.stages.flatMap(s => s.items.map(i => ({ ...i, stage: s }))) : [];
export const findItem = id => allItems().find(i => i.id === id) || null;
export const ans = id => S.answers[id] || { item_id: id, text: "", basis: "guess", source: "", waiting: false, waiting_on: "", skipped: false };
export const seat = id => S.seats[id] || { conv_id: id, name: "", notes: "", asked: [], request: "", questions: "" };
export const convFor = who => { const r = route(); return r ? r.conversations.find(c => c.who === who) : null; };
export const seatName = c => (seat(c.id).name || "").trim();
export const claudeReady = () => !!(S.settings && S.settings.claude && S.settings.claude.available);
export const claudeMessage = () => (S.settings && S.settings.claude && S.settings.claude.message) || "No Claude credentials are configured.";

export function basisText(a) {
  const src = (a.source || "").trim();
  return a.basis === "told" ? "told" + (src ? " by " + src : "") : a.basis === "seen" ? "seen myself" + (src ? ": " + src : "") : "my guess";
}

export function itemState(id) {
  const a = ans(id);
  if ((a.text || "").trim()) return { k: "done", label: "Answered · " + basisText(a) };
  if (a.waiting) return { k: "waiting", label: "Waiting on " + ((a.waiting_on || "").trim() || "someone") };
  if (a.skipped) return { k: "skipped", label: "Set aside" };
  return { k: "open", label: "Not started" };
}

/** Change an answer here and save it. */
export function saveAnswer(id, patch, now) {
  S.answers[id] = { ...ans(id), ...patch };
  return queue("answer:" + id, patch, async (p, opts) => { const saved = await put("/answers/" + encodeURIComponent(id), p, opts); S.answers[id] = { ...saved, ...pendingOver(S.answers[id], saved, p) }; }, now);
}

export function saveSeat(id, patch, now) {
  S.seats[id] = { ...seat(id), ...patch };
  return queue("seat:" + id, patch, (p, opts) => put("/seats/" + encodeURIComponent(id), p, opts), now);
}

export function saveWorkspace(patch, now) {
  S.ws = { ...S.ws, ...patch };
  return queue("workspace", patch, async (p, opts) => { const saved = await put("/workspace", p, opts); S.ws = { ...saved, ...keepNewer(S.ws, p) }; }, now);
}

// While a write was in flight the PM may have typed more. Keep what is on screen for the fields that moved on.
function pendingOver(local, saved, sent) {
  const out = {};
  for (const k of Object.keys(sent)) if (local[k] !== sent[k]) out[k] = local[k];
  return out;
}
function keepNewer(local, sent) { return pendingOver(local, null, sent); }
