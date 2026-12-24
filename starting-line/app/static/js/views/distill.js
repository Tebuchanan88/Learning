// What Direction and Roadmap share: versions, drafting, saving the PM's edits, adopting, and
// "what is new since the adopted version" (worked out by the server from the record).
import { get, post, put } from "../api.js";
import { h, fmtDate, act, errorLine } from "../dom.js";
import { queue, flush } from "../save.js";
import { S, claudeReady } from "../state.js";
import { claudeNote, provenance } from "../parts.js";

export async function loadVersions(kind, arg) {
  const { distillations, standing } = await get("/distillations?kind=" + kind);
  const current = distillations.find(d => String(d.id) === String(arg)) || distillations[0] || null;
  return { versions: distillations, current, standing: standing || null };
}

/** Save the whole content of a draft. `content()` returns what to send; `after(saved)` gets the stored version back. */
export function saveDraft(d, content, after, now) {
  return queue("distill:" + d.id, {}, async () => { const saved = await put("/distillations/" + d.id, { content: content() }); if (after) after(saved); }, now);
}

export function draftControls(kind, ctx, has) {
  const err = errorLine();
  const btn = h("button", { class: has ? "btn" : "btn primary", type: "button", id: "draft-btn", text: has ? `Draft a new ${kind} from my material` : `Draft a ${kind} from my material` });
  btn.addEventListener("click", () => act(btn, "Reading your answers and documents…", async () => {
    const d = await post("/distill/" + kind);
    ctx.go(kind + "/" + d.id);
  }, err));
  return h("div", { class: "stack" }, claudeReady() ? h("div", { class: "row" }, btn) : claudeNote(), err);
}

export function versionBar(kind, versions, current) {
  const adopted = versions.find(v => v.status === "adopted");
  const label = v => `Version ${v.version}, ${v.status === "adopted" ? "adopted " + fmtDate(v.adopted_at) : "draft of " + fmtDate(v.created_at)}`;
  return h("div", { class: "stack tight versions" },
    h("p", {}, h("strong", { id: "version-label", text: label(current) }), current.model ? h("span", { class: "muted", text: " · drafted with " + current.model }) : null),
    current.status === "draft" && adopted ? h("p", { class: "muted" }, "The one you adopted is ", h("a", { href: `#${kind}/${adopted.id}`, text: "version " + adopted.version }), ".") : null,
    versions.length > 1 ? h("details", {}, h("summary", { class: "small", text: "Every version" }), h("ul", { style: "padding-left:18px;margin-top:6px" }, versions.map(v => h("li", {}, v.id === current.id ? label(v) + " (this one)" : h("a", { href: `#${kind}/${v.id}`, text: label(v) }))))) : null);
}

/** New sources, new lines and changed answers since the adopted version, as sentences. */
export function sinceAdopted(d, kind) {
  const s = d.since_adopted;
  if (!s || s.adopted_id === d.id && !s.any) return null;
  const head = `Since you adopted version ${s.adopted_version} on ${fmtDate(s.adopted_at)}`;
  if (!s.any) return h("p", { class: "small muted", text: head + ", nothing new has been loaded and no answer has changed." });
  const fromOld = s.statements.filter(x => !s.sources.some(src => src.id === x.source_id));
  const titles = [...new Map(fromOld.map(x => [x.source_id, x])).values()];
  return h("div", { class: "note stack tight", id: "since-adopted" }, h("p", {}, h("strong", { text: head + ":" })),
    h("ul", { style: "padding-left:18px" },
      s.sources.map(src => h("li", {}, h("a", { href: "#library/" + src.id, text: src.title }), " was added", src.status === "read" ? "" : " (not read yet)", ".")),
      titles.map(x => h("li", {}, "New lines were filed from ", h("a", { href: "#library/" + x.source_id, text: x.source_title }), ".")),
      s.answers.map(a => h("li", {}, "You changed your answer to: ", h("a", { href: "#move/" + a.item_id, text: a.question })))),
    d.status === "adopted" ? h("p", { class: "small", text: `This ${kind} was adopted before that. Draft a new one to take it in.` }) : null);
}

/** `extra` is a node shown above the button: on Direction, a sentence while no word of the draft has been changed. */
export function adoptControls(d, kind, ctx, label, note, extra) {
  if (d.status === "adopted") return h("p", { class: "small muted", id: "adopted-note", text: `Adopted on ${fmtDate(d.adopted_at)}` + (d.untouched ? `, as ${d.model === "the stand-in" ? "the stand-in" : "Claude"} drafted it: no word was changed and nothing was taken out first` : "") + ". It is a record now and cannot be edited. Draft a new one to change it." });
  const err = errorLine();
  const btn = h("button", { class: "btn primary", type: "button", id: "adopt-btn", text: label });
  btn.addEventListener("click", () => act(btn, "Adopting…", async () => {
    await flush("distill:" + d.id);
    await post("/distillations/" + d.id + "/adopt");
    if (kind === "direction") S.ws = await get("/workspace");
    ctx.refresh();
  }, err));
  const replaces = d.replaces_position ? h("p", { class: "warnbox", id: "replaces-note", text: "This replaces what you wrote under \u201cWhere you stand\u201d on Today: \u201c" +
    (d.replaces_position.length > 220 ? d.replaces_position.slice(0, 219) + "…" : d.replaces_position) + "\u201d Your words are kept there under \u201cEarlier versions of where you stood\u201d." }) : null;
  return h("div", { class: "stack" }, replaces, extra || null, h("div", { class: "row" }, btn), h("p", { class: "small muted", text: note }), err);
}

/** Said on both screens: whose a draft is, and what a citation does and does not show. */
export const DRAFT_RULE = "A draft is Claude\u2019s until you adopt it. Adopting is your act: read each sentence against the line it cites and change the words first. Each citation shows where to check. It does not prove the sentence follows from it.";

export const draftNotes = (d, what) => h("div", { class: "stack tight", id: "draft-notes" }, provenance(d.removed_count, d.context_note, what, d.review && d.review.sentence));

/** Said beside Adopt while no word of a draft has been changed. A sentence, never a lock: Adopt stays. */
export const untouchedNote = () => h("p", { class: "small", id: "untouched-note", hidden: true, text: "You have not changed a word of this draft. Read each sentence against the line it cites before you adopt it. If you adopt it as it is, these words become yours." });
