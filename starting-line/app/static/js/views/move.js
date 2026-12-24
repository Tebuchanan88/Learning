// A move card: the moves, what a real answer looks like, the PM's own answer, and what their
// documents say on this question. Each part below the answer redraws on its own, so the answer
// field is never rebuilt while it is in use.
import { get, post, patch } from "../api.js";
import { h, fill, field, fmtDate, toast, act, errorLine, plural } from "../dom.js";
import { route, allItems, findItem, ans, convFor, seatName, basisText, saveAnswer, claudeReady } from "../state.js";
import { quoteCard, kindTag, attribution, sourceDate, setStatus, claudeNote, maker } from "../parts.js";
import { viewRoute } from "./route.js";
import { decisionForm, decisionCard } from "./ledger.js";

const KIND = { ask: "Ask", look: "Look at", try: "Try", decide: "Decide" };
const BASIS = { guess: "My guess: nobody told me", told: "I was told", seen: "I saw it myself" };

export async function viewMove(ctx) {
  const it = findItem(ctx.arg);
  if (!it) return viewRoute(ctx);
  const r = route(), id = it.id, a = ans(id), all = allItems(), ix = all.findIndex(i => i.id === id);
  const secs = it.feeds.map(f => r.brief.sections.find(s => s.id === f)).filter(Boolean);

  // ---- the PM's answer ----
  const answer = h("textarea", { class: "tall", id: "f-answer", value: a.text || "", oninput: ev => saveAnswer(id, { text: ev.target.value }) });
  const source = h("input", { type: "text", maxlength: 160, value: a.source || "", oninput: ev => saveAnswer(id, { source: ev.target.value }) });
  const sourceField = field("", source);
  const waitingOn = h("input", { type: "text", maxlength: 160, value: a.waiting_on || "", oninput: ev => saveAnswer(id, { waiting_on: ev.target.value }) });
  const waitingField = field("Who are you waiting on, and for what?", waitingOn);
  const waitBtn = h("button", { class: "btn small", type: "button", text: "Waiting on someone", onclick: () => { const cur = ans(id); saveAnswer(id, { waiting: !cur.waiting, skipped: false }, true); sync(); } });
  const skipBtn = h("button", { class: "btn small", type: "button", text: "Set aside for now", onclick: () => { const cur = ans(id); saveAnswer(id, { skipped: !cur.skipped, waiting: false }, true); sync(); } });
  const radios = h("div", { class: "choices" }, Object.entries(BASIS).map(([k, label]) =>
    h("label", {}, h("input", { type: "radio", name: "basis", value: k, checked: (a.basis || "guess") === k, onchange: () => { saveAnswer(id, { basis: k }, true); sync(); } }), label)));
  function sync() {
    const cur = ans(id), basis = cur.basis || "guess";
    sourceField.hidden = basis === "guess";
    sourceField.querySelector("label").textContent = basis === "told" ? "Who told you?" : "Where did you see it?";
    waitingField.hidden = !cur.waiting;
    waitBtn.setAttribute("aria-pressed", String(!!cur.waiting));
    skipBtn.setAttribute("aria-pressed", String(!!cur.skipped));
  }
  sync();

  const qOut = h("div", { class: "ai stack", hidden: true });
  const qBtn = h("button", { class: "btn small", type: "button", text: "Question my answer" });
  qBtn.addEventListener("click", async () => {
    qOut.hidden = false;
    if (!answer.value.trim()) { fill(qOut, h("p", { text: "Write an answer first, even a rough one." })); return; }
    const err = errorLine();
    fill(qOut, err);
    await act(qBtn, "Reading your answer…", async () => {
      await saveAnswer(id, { text: answer.value }, true);
      const out = await post("/ai/question-answer/" + encodeURIComponent(id));
      fill(qOut, h("span", { class: "eyebrow", text: "Questions about your answer" }),
        out.questions.length ? out.questions.map(q => h("div", { class: "stack tight" }, h("p", { class: "say", text: q.question }), h("p", { class: "small muted" }, "About your words: ", h("mark", { text: q.quoted }))))
          : h("p", { text: "No questions came back for this answer." }),
        out.dropped ? h("p", { class: "warnbox", text: `${out.dropped} ${plural(out.dropped, "question")} ${out.dropped === 1 ? "was" : "were"} dropped: ${out.dropped === 1 ? "it" : "they"} quoted words that are not in your answer, or went past three.` }) : null,
        out.served_note ? h("p", { class: "small muted served-note", text: out.served_note }) : null,
        h("p", { class: "small muted", text: "These only quote what you wrote. Answer them by changing your answer, or ignore them." }));
    }, err);
  });

  // ---- from your documents ----
  const docs = h("div", { class: "stack loose" }, h("p", { class: "muted", text: "Looking in your documents…" }));
  async function loadDocs() {
    let st, cf;
    try { [st, cf] = await Promise.all([get("/statements?item_id=" + encodeURIComponent(id)), get("/conflicts?item_id=" + encodeURIComponent(id))]); }
    catch (e) { fill(docs, h("p", { class: "warnbox", text: "The lines filed against this question could not be loaded. " + e.message })); return; }
    if (!ctx.alive()) return;
    const live = st.statements.filter(s => s.status !== "dismissed"), gone = st.statements.filter(s => s.status === "dismissed");
    const open = cf.conflicts.filter(c => c.status === "open"), settled = cf.conflicts.filter(c => c.status === "settled");
    const useBtn = s => h("button", { class: "btn small", type: "button", text: "Use in my answer", onclick: () => use(s) });
    const checkOut = h("p", { class: "small", hidden: true }), checkErr = errorLine();
    const checkBtn = h("button", { class: "btn small", type: "button", text: "Check for disagreements again" });
    checkBtn.addEventListener("click", () => act(checkBtn, "Comparing…", async () => {
      const out = await post("/ai/find-conflicts/" + encodeURIComponent(id));
      const msg = `${out.checked} ${plural(out.checked, "passage")} ${out.checked === 1 ? "was" : "were"} compared with each other and with your answer. ` +
        (out.added ? `${out.added} new ${plural(out.added, "disagreement")} found.` : "No new disagreement was found.") +
        (out.left_out ? ` ${out.left_out} more ${plural(out.left_out, "passage")} ${out.left_out === 1 ? "was" : "were"} left out: there are too many to compare at once.` : "") +
        (out.dropped ? ` ${out.dropped} ${plural(out.dropped, "pair")} ${maker()} returned named a passage it was not given and ${out.dropped === 1 ? "was" : "were"} dropped.` : "");
      if (out.added) { await loadDocs(); toast(msg); } else { checkOut.textContent = msg; checkOut.hidden = false; }
    }, checkErr));
    fill(docs, 
      open.length ? h("div", { class: "stack" }, h("h3", { text: open.length === 1 ? "A disagreement" : "Disagreements" }), open.map(c => conflictCard(c, loadDocs))) : null,
      live.length ? h("div", { class: "quotes" }, live.map(s => quoteCard(s, { onChange: loadDocs, extra: useBtn, itemId: id })))
        : h("p", {}, h("span", { class: "gap", text: "Nothing from your documents is filed against this question yet." }), " ", h("a", { href: "#library", text: "Add material in the library" }), ", or keep going from conversations."),
      live.length && claudeReady() ? h("div", { class: "stack tight" }, h("div", { class: "row" }, checkBtn), checkOut, checkErr) : null,
      settled.length ? h("details", {}, h("summary", { class: "small", text: "Settled disagreements" }), h("div", { class: "stack", style: "margin-top:10px" }, settled.map(c => conflictCard(c, loadDocs)))) : null,
      gone.length ? h("details", {}, h("summary", { class: "small", text: "Dismissed lines" }), h("div", { class: "quotes", style: "margin-top:10px" }, gone.map(s => quoteCard(s, { onChange: loadDocs })))) : null);
  }
  async function use(s) {
    const line = `\u201c${s.quote}\u201d (${attribution(s)})`;
    const before = answer.value.replace(/\s+$/, "");
    answer.value = before ? before + "\n\n" + line : line;
    saveAnswer(id, { text: answer.value }, true);
    toast("Added to your answer, with where it came from. Say in your own words what you make of it.");
    if (s.status === "new") { try { await setStatus(s, "kept"); } catch (e) { toast(e.message); } loadDocs(); }
  }
  loadDocs();

  // ---- a decision of the PM's own, filed from this card onto the ledger ----
  const decided = h("div", { class: "stack" });
  const decideBox = h("details", { id: "decide-box" }, h("summary", { class: "small", text: "File a decision of your own" }));
  async function loadDecisions() {
    let out;
    try { out = await get("/decisions?item_id=" + encodeURIComponent(id)); }
    catch (e) { fill(decided, h("p", { class: "warnbox", text: "Your decisions filed from this move could not be loaded. " + e.message })); return; }
    if (!ctx.alive()) return;
    fill(decided, out.decisions.length ? h("div", { class: "quotes" }, out.decisions.map(d => decisionCard(d, loadDecisions))) : null);
  }
  decideBox.append(h("div", { style: "margin-top:10px" }, decisionForm(id, () => { decideBox.open = false; loadDecisions(); })));
  loadDecisions();

  // ---- how the answer changed ----
  const histBody = h("div", { class: "stack", style: "margin-top:10px" });
  const history = h("details", { class: "card", ontoggle: async ev => {
    if (!ev.target.open) return;
    fill(histBody, h("p", { class: "muted", text: "Loading…" }));
    try {
      const out = await get("/answers/" + encodeURIComponent(id) + "/history");
      fill(histBody, out.history.length
        ? out.history.map(x => h("div", { class: "stack tight" }, h("p", { class: "small muted", text: fmtDate(x.changed_at) + " · " + basisText(x) }), h("p", { class: "pre", text: x.text || "(emptied)" })))
        : h("p", { class: "muted", text: "No earlier versions yet. Each change to the words or to what they rest on is kept here." }),
        h("p", { class: "small muted", text: "Newest first. Edits made within ten minutes of each other are kept as one." }));
    } catch (e) { fill(histBody, h("p", { class: "warnbox", text: e.message })); }
  } }, h("summary", { text: "How this answer has changed" }), histBody);

  return [
    h("p", {}, h("a", { class: "link", href: "#route", text: "Back to the route" })),
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: it.stage.name + " · " + it.stage.when }), h("h1", { text: it.question }), h("p", { class: "lede", text: it.why })),
    h("section", { class: "card" }, h("h3", { text: "The moves" }), h("ul", { class: "moves" }, it.moves.map(mv => {
      const c = mv.kind === "ask" ? convFor(mv.who) : null, n = c ? seatName(c) : "";
      return h("li", {}, h("span", { class: "kind " + mv.kind, text: KIND[mv.kind] || mv.kind }),
        mv.who ? h("span", { class: "who" }, c ? h("a", { href: "#person/" + c.id, text: mv.who + (n ? " (" + n + ")" : "") }) : mv.who) : null,
        h("p", { class: "say", text: mv.kind === "ask" ? "\u201c" + mv.text + "\u201d" : mv.text }));
    }))),
    h("section", { class: "card" }, h("dl", { class: "facts" }, h("dt", { text: "A real answer" }), h("dd", { text: it.goodAnswer }), h("dt", { text: "For example" }), h("dd", { class: "say", style: "font-size:16.5px", text: it.example }), h("dt", { text: "The trap" }), h("dd", { text: it.trap }))),
    h("section", { class: "card", id: "answer-card" },
      h("div", { class: "f" }, h("label", { for: "f-answer", text: it.answerPrompt }), answer),
      h("fieldset", { class: "f" }, h("legend", { text: "What does this rest on?" }), radios),
      sourceField,
      h("div", { class: "row" }, waitBtn, skipBtn, claudeReady() ? qBtn : null),
      waitingField, qOut, claudeNote(),
      h("p", { class: "small muted", text: "Goes into your brief under: " + secs.map(s => s.heading).join("; ") + "." })),
    h("section", { class: "card", id: "from-documents" }, h("h3", { text: "From your documents" }),
      h("p", { class: "small muted", text: "Exact lines from what you loaded, filed against this question. Keep the ones that matter and dismiss the rest. A line that belongs elsewhere can be filed against another question. The answer above stays yours." }), docs),
    h("section", { class: "card", id: "own-decision" }, h("h3", { text: "A decision of your own" }),
      h("p", { class: "small muted" }, "If this move ended in a decision you took, put it on the ", h("a", { href: "#ledger", text: "ledger" }), " with its day, and a day to look at it again if you want one. Today tells you when that day comes."),
      decided, decideBox),
    history,
    h("div", { class: "row between" }, ix > 0 ? h("a", { class: "link", href: "#move/" + all[ix - 1].id, text: "Previous move" }) : h("span", {}), ix < all.length - 1 ? h("a", { class: "link", href: "#move/" + all[ix + 1].id, text: "Next move" }) : null),
  ];
}

function side(part) {
  // The words shown are the ones the two were compared with, not whatever the answer says today.
  if (part.type === "answer") return h("div", {}, h("span", { class: "eyebrow", text: part.changed_since ? "Your answer, as it was then" : "Your answer" }),
    h("p", { class: "say pre", text: part.judged_text }), part.answer && !part.changed_since ? h("p", { class: "small muted", text: basisText(part.answer) }) : null,
    part.changed_since ? h("p", { class: "small muted", text: "You have changed your answer since. Check for disagreements again to compare the new words." }) : null);
  const s = part.statement;
  return h("div", {}, h("span", { class: "eyebrow", text: s.source_title }), h("p", { class: "say" }, kindTag(s.kind), "\u201c" + s.quote + "\u201d"),
    h("p", { class: "small muted" }, [s.speaker, sourceDate(s)].filter(Boolean).join(" · "), " ", h("a", { href: "#library/" + s.source_id + "/s" + s.id, text: "Read it in place" })));
}

/** Two things that disagree, side by side, and who could settle it. */
export function conflictCard(c, onChange) {
  const note = h("input", { type: "text", maxlength: 300, value: c.settled_note || "", placeholder: "A name, or how it was settled" });
  const err = errorLine();
  const settle = status => ev => act(ev.target, "Saving…", async () => { await patch("/conflicts/" + c.id, { status, settled_note: note.value }); onChange(); }, err);
  return h("div", { class: "conflict" },
    h("div", { class: "versus" }, side(c.a), side(c.b)),
    c.status === "open"
      ? [field("Who could settle this?", note, maker()[0].toUpperCase() + maker().slice(1) + " only says these two disagree. Which one is right is for you to find out."),
        h("div", { class: "row" }, h("button", { class: "btn small", type: "button", text: "Mark as settled", onclick: settle("settled") }))]
      : [h("p", { class: "small" }, "Settled", c.settled_note ? ": " + c.settled_note : "."), h("div", { class: "row" }, h("button", { class: "link small plain", type: "button", text: "Open it again", onclick: settle("open") }))],
    err);
}
