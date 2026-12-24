// Pieces several views share: a quote from a source, what a drafted line rests on, a list of moves.
import { patch } from "./api.js";
import { h, fill, fmtDate, toast } from "./dom.js";
import { S, itemState, findItem, allItems, claudeReady, claudeMessage } from "./state.js";

export const SOURCE_KIND = { strategy: "Strategy document", meeting: "Meeting notes", email: "Email", other: "Other" };
export const STATEMENT_KINDS = ["fact", "decision", "commitment", "request", "opinion", "risk", "question"];
const RESTS = { guess: "your guess", told: "what you were told", seen: "what you saw yourself", document: "a document", direction: "your adopted direction" };

export const kindTag = kind => h("span", { class: "kind " + kind, text: kind });
export const sourceLink = s => "#library/" + s.source_id + "/s" + s.id;

/** When a source is from. If the PM gave no date, the day it was added, said as that. */
export const sourceDate = s => s.source_occurred_on ? fmtDate(s.source_occurred_on) : (s.source_added_at ? "added " + fmtDate(s.source_added_at) : "");

/** A speaker with the seat they sit in, where the name typed against a seat is theirs: "Dana Whitfield (Sponsor)". */
export const speakerName = s => s.speaker ? s.speaker + ((s.speaker_seats || []).length ? " (" + s.speaker_seats.map(x => x.who).join(" and ") + ")" : "") : "";
/** Until the PM confirms it, a speaker is an attribution: the name is written near the line, which is not the same as having said it. */
export const speakerWords = s => s.speaker ? (s.speaker_confirmed ? "" : "attributed to ") + speakerName(s) : "";

/**
 * A source's title with its day, joined by `sep`. A debrief saved before the day was taken out of its title
 * already ends with it ("Debrief: Dana Whitfield, 10 Dec 2026"): the day is then not said twice.
 */
export function titleDate(title, date, sep = ", ") {
  return !date || String(title || "").endsWith(date.replace(/^added /, "")) ? (title || "") : [title, date].filter(Boolean).join(sep);
}

export function attribution(s) {
  return [s.speaker, titleDate(s.source_title, sourceDate(s))].filter(Boolean).join(", ");
}

/** File a line against other questions, or take it off some. Sends the whole list. */
export async function refile(s, itemIds) {
  const saved = await patch("/statements/" + s.id, { item_ids: itemIds });
  Object.assign(s, saved);
  return s;
}

export async function setStatus(s, status) {
  const saved = await patch("/statements/" + s.id, { status });
  Object.assign(s, saved);
  return s;
}

/**
 * One quote from a source, with where it came from and what the PM has done with it.
 * opts.onChange(statement) after keep, dismiss, bring back or re-filing. opts.extra: nodes for the action row.
 * opts.showItems: list the questions it is filed against, each with "remove", and offer to file it against another.
 * opts.itemId: the question this card is shown under; offers "Not about this question".
 */
export function quoteCard(s, opts = {}) {
  const card = h("div", { class: "quote" + (s.status === "dismissed" ? " dismissed" : ""), id: "st" + s.id });
  const done = () => { if (opts.onChange) opts.onChange(s); else draw(); };
  const change = status => async ev => {
    ev.target.disabled = true;
    try { await setStatus(s, status); done(); }
    catch (e) { ev.target.disabled = false; toast(e.message); }
  };
  const speaker = body => async ev => {
    ev.target.disabled = true;
    try { Object.assign(s, await patch("/statements/" + s.id, body)); done(); }
    catch (e) { ev.target.disabled = false; toast(e.message); }
  };
  const file = ids => async ev => {
    ev.target.disabled = true;
    try { await refile(s, ids); done(); }
    catch (e) { ev.target.disabled = false; toast(e.message); }
  };
  function filing() {
    if (s.status === "dismissed") return null;
    const others = allItems().filter(i => !s.item_ids.includes(i.id));
    const pick = h("select", { class: "small", "aria-label": "File this line against a question" }, h("option", { value: "", text: s.item_ids.length ? "File against another question…" : "File against a question…" }),
      others.map(i => h("option", { value: i.id, text: i.question.length > 90 ? i.question.slice(0, 89) + "…" : i.question })));
    pick.addEventListener("change", ev => { if (pick.value) file([...s.item_ids, pick.value])(ev); });
    const listed = opts.showItems ? s.item_ids.map(id => { const it = findItem(id); return h("li", {}, h("a", { href: "#move/" + id, text: it ? it.question : id }), " ",
      h("button", { class: "link small plain", type: "button", text: "Remove", "aria-label": "Remove from this question", onclick: file(s.item_ids.filter(x => x !== id)) })); }) : [];
    return h("div", { class: "filing stack tight" },
      opts.showItems ? (listed.length ? [h("p", { class: "meta", text: "Filed against:" }), h("ul", { class: "filed" }, listed)] : h("p", { class: "meta" }, h("span", { class: "gap", text: "Not filed against a question." }))) : null,
      h("div", { class: "row" }, pick,
        opts.itemId && s.item_ids.includes(opts.itemId) ? h("button", { class: "link small plain", type: "button", text: "Not about this question", onclick: file(s.item_ids.filter(x => x !== opts.itemId)) }) : null));
  }
  function draw() {
    card.className = "quote" + (s.status === "dismissed" ? " dismissed" : "");
    const actions = [];
    if (s.status === "new") actions.push(h("button", { class: "btn small", text: "Keep", onclick: change("kept") }), h("button", { class: "btn small", text: "Dismiss", onclick: change("dismissed") }));
    else if (s.status === "kept") actions.push(h("span", { class: "small", text: "Kept." }), h("button", { class: "link small plain", text: "Dismiss", onclick: change("dismissed") }));
    else actions.push(h("span", { class: "small muted", text: "Dismissed." }), h("button", { class: "link small plain", text: "Bring back", onclick: change("new") }));
    fill(card, 
      h("blockquote", {}, opts.noKind ? null : kindTag(s.kind), "\u201c" + s.quote + "\u201d"),
      h("p", { class: "meta" }, s.speaker ? h("span", { class: "speaker", text: speakerWords(s) + " · " }) : "", h("a", { href: sourceLink(s), text: s.source_title }),
        titleDate(s.source_title, sourceDate(s)) !== s.source_title ? " · " + sourceDate(s) : "", s.when_text ? " · says \u201c" + s.when_text + "\u201d" : ""),
      // The name is written near this line in the source. Whether that person said it is for the PM to say, in one press.
      s.speaker && !s.speaker_confirmed && s.status !== "dismissed" ? h("p", { class: "small attributed" }, "Did " + s.speaker + " say this? ",
        h("button", { class: "link small plain", type: "button", text: "Yes, they said it", "aria-label": "Confirm " + s.speaker + " as the speaker", onclick: speaker({ speaker_confirmed: true }) }), " ",
        h("button", { class: "link small plain", type: "button", text: "No, take the name off", "aria-label": "Take " + s.speaker + " off this line", onclick: speaker({ speaker: "" }) })) : null,
      h("div", { class: "row" }, actions, opts.extra ? opts.extra(s) : null),
      filing());
  }
  draw();
  return card;
}

/** "Cites ..." and a chip for each passage, answer or sentence of the adopted direction a line cites. Selecting a chip shows the words and where they are from. */
export function refsRow(line, opts = {}) {
  const cited = line.cited || [], quotes = line.quotes || [];
  const rests = (line.rests_on || []).map(r => RESTS[r] || r);
  const panel = h("div", { class: "refpanel", hidden: true });
  const chips = [];
  let openChip = null;
  const chip = (label, build) => {
    const b = h("button", { class: "ref", type: "button", "aria-expanded": "false", text: label, title: label });
    b.addEventListener("click", () => {
      if (openChip === b) { b.setAttribute("aria-expanded", "false"); panel.hidden = true; openChip = null; return; }
      if (openChip) openChip.setAttribute("aria-expanded", "false");
      openChip = b; b.setAttribute("aria-expanded", "true");
      fill(panel, build()); panel.hidden = false;
    });
    chips.push(b);
  };
  for (const c of cited) {
    if (c.type === "statement") chip(titleDate(c.source_title, sourceDate(c)), () => [
      h("p", { class: "say" }, kindTag(c.kind), "\u201c" + c.quote + "\u201d"),
      h("p", { class: "small muted" }, "From ", h("a", { href: "#library/" + c.source_id + "/s" + c.statement_id, text: c.source_title }), titleDate(c.source_title, sourceDate(c)) !== c.source_title ? ", " + sourceDate(c) : "", ". Open it to read the line where it was written.")]);
    else if (c.type === "answer") chip("Your answer", () => [
      h("p", { class: "small muted", text: c.question }), h("p", { class: "say pre", text: c.text }),
      h("p", { class: "small muted" }, "Your own answer (" + c.basis_text + "). ", h("a", { href: c.link, text: "Open the move" }), ".")]);
    else if (c.type === "direction") chip("Your direction, version " + c.version, () => [
      h("p", { class: "say", text: "\u201c" + c.text + "\u201d" }),
      h("p", { class: "small muted" }, "A sentence of the direction you adopted", fmtDate(c.adopted_at) ? " on " + fmtDate(c.adopted_at) : "", ". ", h("a", { href: c.link, text: "Open that direction" }), ".")]);
    else chips.push(h("span", { class: "ref gone", text: "A passage that has since been removed" }));
  }
  for (const q of quotes) chip(q.source_title + " (not filed)", () => [
    h("p", { class: "say", text: "\u201c" + q.quote + "\u201d" }),
    h("p", { class: "small muted" }, "Found word for word in ", h("a", { href: "#library/" + q.source_id + "/at" + q.start, text: q.source_title }), ". It has not been filed against a question.")]);
  // "Cites", not "rests on": a citation shows where to check. It does not prove the sentence follows from it.
  const lead = rests.length ? "Cites " + rests.join(" and ") + ":" : (line.origin === "mine" ? "Your own line. It cites nothing in the material." : "Cites nothing in the material.");
  // opts.shown: the cited words themselves sit under the line, so a sentence that says more than its source is seen beside it.
  const shown = opts.shown ? h("ul", { class: "cited" },
    cited.filter(c => c.type !== "removed").map(c => c.type === "statement"
      ? h("li", {}, kindTag(c.kind), "\u201c" + c.quote + "\u201d ", h("span", { class: "muted", text: "(" + [speakerWords(c), titleDate(c.source_title, sourceDate(c))].filter(Boolean).join(", ") + ")" }))
      : c.type === "direction" ? h("li", {}, "\u201c" + c.text + "\u201d ", h("span", { class: "muted", text: "(your adopted direction, version " + c.version + (c.repeats_commitment ? "; this sentence cites only a commitment already made" : "") + ")" }))
      : h("li", {}, "\u201c" + c.text + "\u201d ", h("span", { class: "muted", text: "(your answer, " + c.basis_text + ")" }))),
    quotes.map(q => h("li", {}, "\u201c" + q.quote + "\u201d ", h("span", { class: "muted", text: "(" + q.source_title + ", not filed)" })))) : null;
  // Said by the server when all a line cites is opinion. The line stays; the note is for the PM to weigh.
  const note = line.note ? h("p", { class: "small opinion-note" }, h("strong", { text: line.note }), " A compliment or a stated intention shows what someone said, not what they do.") : null;
  return h("div", { class: "stack tight" }, h("div", { class: "refs" }, h("span", { text: lead }), chips), note, shown, panel);
}

/** A list of route questions, each a link to its move card with its state in words. */
/** `lined`: {item id: [source titles]} for questions with lines from the documents not yet looked at. No numbers. */
export function itemList(items, tagFirstTwoDays, lined) {
  return h("ul", { class: "items" }, items.map(i => {
    const st = itemState(i.id), has = lined && lined[i.id];
    return h("li", {}, h("a", { href: "#move/" + i.id }, h("span", {}, i.question, tagFirstTwoDays && tagFirstTwoDays.includes(i.id) ? h("span", { class: "tag", text: "first two days" }) : null),
      h("span", { class: "state " + st.k }, st.label, has ? h("span", { class: "lined", text: st.k === "done" ? " · new lines from your documents" : " · your documents have lines on this" }) : null)));
  }));
}

/** Shown wherever a Claude feature sits, when it cannot run here. */
export function claudeNote() {
  if (claudeReady()) return null;
  return h("p", { class: "warnbox", text: claudeMessage() });
}

export const fake = () => !!(S.settings && S.settings.fake_llm);

/**
 * Who to name in a sentence about work that was done: "Claude", or "the stand-in" when the stand-in did it.
 * `note` is what the server recorded with the work (a draft's or an answer's context note, a source's read note,
 * a served note): it carries the stand-in's own sentence when the stand-in made it. With no record to read,
 * pass nothing and the answer is what does the work in this sitting. The stand-in never passes as Claude.
 */
export const maker = note => (note == null ? fake() : String(note).includes("made by the stand-in")) ? "the stand-in" : "Claude";

/** What was removed and what was read, said plainly under anything Claude drafted. */
/** `review`: the server's sentence on how many of the lines cited the PM has not reviewed yet. */
export function provenance(removedCount, contextNote, what = "sentence", review = "") {
  const out = [];
  if (review) out.push(h("p", { class: "small review-note", text: review }));
  if (removedCount) out.push(h("p", { class: "warnbox", text: `${removedCount} ${what}${removedCount === 1 ? "" : "s"} ${maker(contextNote)} wrote ${removedCount === 1 ? "was" : "were"} removed: ${removedCount === 1 ? "it" : "they"} cited nothing in your material, or named someone or gave a number that is not in what ${removedCount === 1 ? "it cites" : "they cite"}.` }));
  else out.push(h("p", { class: "small muted", text: `No ${what}s had to be removed: every one cites your material.` }));
  if (contextNote) out.push(h("p", { class: "small muted", text: "What was read: " + contextNote }));
  return out;
}
