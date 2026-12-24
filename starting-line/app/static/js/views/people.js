// People: the seats on the route, the names found in documents, and one person's page for preparing and taking notes.
import { get, post } from "../api.js";
import { h, fill, field, fmtDate, copy, act, errorLine, plural, todayIso } from "../dom.js";
import { S, route, findItem, seat, seatName, saveSeat, claudeReady } from "../state.js";
import { itemList, claudeNote, maker, titleDate } from "../parts.js";
import { privacyLine, statusWords } from "./library.js";

// The three prompts of a debrief, as the server files them (routes/ai.py DEBRIEF_PROMPTS).
const DEBRIEF = [["said", "What did they say?", "In their words, as near as you have them."], ["surprised", "What surprised you?", "What you did not expect to hear. This is your reading, not theirs, so it is not sent to be read or put in the library: it is added to your notes for this seat, above, under the day."], ["asked_for", "What did they ask you for?", "Anything you now owe them, and by when if they said."]];
// What each kind of comment on a question means, in a sentence.
const PROBLEM = {
  leading: "This may be a leading question: it suggests its own answer.",
  hypothetical: "This asks what they would do, not what they did.",
  future: "This asks about the future, and a prediction costs nothing to give.",
  opinion: "This asks for an opinion where a past event would show more.",
};
const debriefDrafts = {};   // seat id -> what has been typed and not yet saved, so leaving the page does not lose it

export async function viewPeople(ctx) {
  const r = route();
  const { mentions } = await get("/mentions");
  const seated = name => r.conversations.find(c => seatName(c).toLowerCase() === name.toLowerCase());
  const names = h("datalist", { id: "found-names" }, mentions.map(m => h("option", { value: m.name })));

  const found = mentions.length ? h("section", { class: "card" }, h("h3", { text: "Names found in your documents" }),
    h("p", { class: "small muted", text: "Each of these is written, word for word, in something you loaded. Whose seat they sit in is for you to say." }),
    mentions.map(m => {
      const c = seated(m.name);
      const pick = h("select", { "aria-label": "Put " + m.name + " in a seat", onchange: async ev => {
        const id = ev.target.value; if (!id) return;
        ev.target.blur();
        await saveSeat(id, { name: m.name }, true);
        ctx.refresh();
      } }, h("option", { value: "", text: "Put in a seat…" }), r.conversations.map(x => h("option", { value: x.id, text: x.who + (seatName(x) ? " (now " + seatName(x) + ")" : "") })));
      return h("div", { class: "row between", data: { mention: m.name } },
        h("div", { class: "stack tight" }, h("strong", { text: m.name }), h("span", { class: "small muted" }, "In ", m.sources.map((s, i) => [i ? ", " : "", h("a", { href: "#library/" + s.id, text: s.title })]))),
        c ? h("span", { class: "small" }, "In the seat: ", h("a", { href: "#person/" + c.id, text: c.who })) : pick);
    })) : null;

  return [
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: "People" }), h("h1", { text: "Most of what you need is in other people's heads." }),
      h("p", { class: "lede", text: "These are the seats on your route, in the order to fill them. Put a real name against each. An empty seat is a question for your next conversation: who is this person?" })),
    found, names,
    r.conversations.map(c => {
      const gap = h("p", { class: "small", hidden: !!seatName(c) }, h("span", { class: "gap", text: "Not known yet." }), " Ask someone you can reach today who this is.");
      const name = h("input", { type: "text", maxlength: 120, value: seat(c.id).name || "", placeholder: "Not known yet", list: "found-names",
        oninput: ev => { saveSeat(c.id, { name: ev.target.value }); gap.hidden = !!ev.target.value.trim(); } });
      return h("section", { class: "card" }, h("div", { class: "row between" }, h("h3", { text: c.who }), h("span", { class: "small muted", text: c.when })),
        h("p", { text: c.why }), field("Their name", name), gap,
        h("div", { class: "row" }, h("a", { class: "btn small", href: "#person/" + c.id, text: "Prepare and take notes" })));
    }),
  ];
}

function personAsks(c) {
  const out = [];
  for (const id of c.itemIds) {
    const it = findItem(id); if (!it) continue;
    it.moves.forEach((mv, i) => { if (mv.kind === "ask" && mv.who === c.who) out.push({ key: id + "#" + i, text: mv.text }); });
  }
  return out;
}

export function viewPerson(ctx) {
  const r = route(), c = r.conversations.find(x => x.id === ctx.arg);
  if (!c) return viewPeople(ctx);
  const s = seat(c.id), n = seatName(c), items = c.itemIds.map(findItem).filter(Boolean);

  const request = h("textarea", { value: s.request || "", id: "f-request", oninput: ev => saveSeat(c.id, { request: ev.target.value }) });
  const draftOut = h("div", { class: "ai stack", hidden: true }), err = errorLine();
  const draftBtn = h("button", { class: "btn small", type: "button", text: "Draft the request" });
  draftBtn.addEventListener("click", () => act(draftBtn, "Drafting…", async () => {
    await saveSeat(c.id, { request: request.value }, true);
    const out = await post("/ai/draft-request/" + encodeURIComponent(c.id));
    const removedNote = out.removed ? h("p", { class: "warnbox", text: `${out.removed} ${plural(out.removed, "sentence")} ${maker(out.served_note || "")} wrote ${out.removed === 1 ? "was" : "were"} removed: ${out.removed === 1 ? "it" : "they"} went past three sentences or carried a number that is not in your setup.` }) : null;
    const removed = [removedNote, out.served_note ? h("p", { class: "small muted served-note", text: out.served_note }) : null];
    draftOut.hidden = false;
    if (!out.draft) { fill(draftOut, h("p", { text: "Nothing usable came back. Write the request yourself in three lines: who you are, what you want to understand, and how long it will take." }), removed); return; }
    if (out.saved) { request.value = out.draft; saveSeat(c.id, { request: out.draft }, true); fill(draftOut, h("p", { class: "small muted", text: "Drafted into the box below. Change it until it sounds like you, then send it yourself." }), removed); return; }
    fill(draftOut, h("span", { class: "eyebrow", text: "A draft" }), h("p", { class: "say", text: out.draft }), removed,
      h("p", { class: "small muted", text: "You already have a request written, so this was not put in its place." }),
      h("div", { class: "row" }, h("button", { class: "btn small", type: "button", text: "Use this draft instead", onclick: () => { request.value = out.draft; saveSeat(c.id, { request: out.draft }, true); draftOut.hidden = true; } })));
  }, err));

  const asked = new Set(s.asked || []);
  const questions = personAsks(c).map(q => {
    const row = h("div", { class: "q" + (asked.has(q.key) ? " asked" : "") });
    const btn = h("button", { type: "button", "aria-pressed": String(asked.has(q.key)), "aria-label": "Mark as asked", text: asked.has(q.key) ? "\u2713" : "" });
    btn.addEventListener("click", () => {
      if (asked.has(q.key)) asked.delete(q.key); else asked.add(q.key);
      const on = asked.has(q.key);
      row.className = "q" + (on ? " asked" : ""); btn.setAttribute("aria-pressed", String(on)); btn.textContent = on ? "\u2713" : "";
      saveSeat(c.id, { asked: [...asked] }, true);
    });
    row.append(btn, h("p", { class: "say", text: q.text }));
    return row;
  });
  const notes = h("textarea", { class: "tall", value: s.notes || "", oninput: ev => saveSeat(c.id, { notes: ev.target.value }) });

  // ---- the PM's own questions, and Claude's check of them ----
  const own = h("textarea", { id: "f-own-questions", value: s.questions || "", style: "min-height:90px", placeholder: "One question to a line.", oninput: ev => saveSeat(c.id, { questions: ev.target.value }) });
  const checkOut = h("div", { class: "ai stack", id: "question-check", hidden: true }), checkErr = errorLine();
  const checkBtn = h("button", { class: "btn small", type: "button", text: "Check my questions" });
  checkBtn.addEventListener("click", () => {
    if (!own.value.trim()) { checkOut.hidden = false; fill(checkOut, h("p", { text: "Write your own questions first, one to a line." })); return; }
    act(checkBtn, "Reading your questions…", async () => {
      await saveSeat(c.id, { questions: own.value }, true);
      const out = await post("/ai/check-questions/" + encodeURIComponent(c.id));
      checkOut.hidden = false;
      fill(checkOut, h("span", { class: "eyebrow", text: "About your questions" }),
        out.questions.map(q => h("div", { class: "stack tight checked", data: { comments: q.comments.length } }, h("p", { class: "say", text: q.text }),
          q.comments.length ? q.comments.map(k => h("div", { class: "stack tight" },
            h("p", { class: "small" }, PROBLEM[k.problem] || k.problem, k.quoted !== q.text ? [" About your words: ", h("mark", { text: k.quoted })] : null),
            k.reworded ? h("p", { class: "small" }, "A question to consider in its place: ", h("span", { class: "say", text: k.reworded })) : null))
            : h("p", { class: "small muted", text: "Nothing was raised about this one." }))),
        out.dropped ? h("p", { class: "warnbox", text: `${out.dropped} ${plural(out.dropped, "comment")} ${maker(out.served_note || "")} wrote ${out.dropped === 1 ? "was" : "were"} dropped: ${out.dropped === 1 ? "it" : "they"} did not quote your question word for word.` }) : null,
        out.rewordings_left_off ? h("p", { class: "warnbox", text: `${out.rewordings_left_off} suggested ${plural(out.rewordings_left_off, "rewording")} ${out.rewordings_left_off === 1 ? "was" : "were"} left off: ${out.rewordings_left_off === 1 ? "it was" : "they were"} not a question, or brought in a name or a number that is not in your questions.` }) : null,
        out.served_note ? h("p", { class: "small muted served-note", text: out.served_note }) : null,
        h("p", { class: "small muted", text: "Your questions are not changed. Each comment quotes your own words, and a rewording is only something to consider: take it, change it or leave your question as it is." }));
    }, checkErr);
  });

  // ---- the debrief: notes on one conversation, saved as a source for this seat and day, and read like any other ----
  const draft = debriefDrafts[c.id] || (debriefDrafts[c.id] = { said: "", surprised: "", asked_for: "", occurred_on: todayIso() });
  const boxes = DEBRIEF.map(([key, label, help]) => field(label, h("textarea", { value: draft[key], style: "min-height:80px", data: { debrief: key }, oninput: ev => { draft[key] = ev.target.value; } }), help));
  const day = h("input", { type: "date", value: draft.occurred_on, onchange: ev => { draft.occurred_on = ev.target.value; } });
  const debriefErr = errorLine(), debriefOut = h("div", { class: "stack tight", id: "debrief-out" });
  const debriefBtn = h("button", { class: "btn", type: "submit", text: "Save the debrief and read it" });
  const earlier = h("div", { class: "stack tight", id: "debriefs" });
  async function loadDebriefs() {
    let out;
    try { out = await get("/sources"); } catch (e) { return; }
    if (!ctx.alive()) return;
    const mine = out.sources.filter(x => x.seat_id === c.id);
    fill(earlier, mine.length ? [h("p", { class: "small muted", text: "Debriefs saved for this seat:" }),
      h("ul", { class: "filed" }, mine.map(x => h("li", {}, h("a", { href: "#library/" + x.id, text: titleDate(x.title, fmtDate(x.occurred_on)) }), " ", h("span", { class: "small muted", text: statusWords(x) })))) ] : null);
    if (mine.some(x => x.status === "reading")) { const t = setTimeout(loadDebriefs, 1500); ctx.onCleanup(() => clearTimeout(t)); }
  }
  const debriefForm = h("form", { class: "card", id: "debrief-form", onsubmit: ev => {
    ev.preventDefault();
    if (!DEBRIEF.some(([key]) => draft[key].trim())) { debriefErr.textContent = "Write your notes under at least one of the three prompts first."; debriefErr.hidden = false; return; }
    act(debriefBtn, "Saving…", async () => {
      await saveSeat(c.id, { notes: notes.value }, true);   // what surprised you is added to these notes on the server: send what is typed first
      const out = await post("/seats/" + encodeURIComponent(c.id) + "/debrief", draft);
      debriefForm.querySelectorAll("textarea").forEach(t => { t.value = ""; });
      Object.assign(draft, { said: "", surprised: "", asked_for: "" });
      if (out.kept_as_note && out.seat) { S.seats[c.id] = { ...seat(c.id), notes: out.seat.notes }; notes.value = out.seat.notes; }
      fill(debriefOut, out.reading
        ? h("p", { class: "small" }, "Saved to the library as ", h("a", { href: "#library/" + out.source.id, text: titleDate(out.source.title, fmtDate(out.source.occurred_on)) }), ". It is being read now, and its lines are filed against your questions like those of any other source. Keep or dismiss them on the move cards.")
        : out.source ? h("p", { class: "warnbox" }, out.message, " ", h("a", { href: "#library/" + out.source.id, text: "Open it in the library" }), ".") : null,
        out.kept_as_note && (out.reading || !out.source) ? h("p", { class: "small", id: "debrief-kept", text: out.message }) : null);
      loadDebriefs();
    }, debriefErr);
  } }, h("h3", { text: "Debrief" }),
    h("p", { class: "small muted", text: "Straight after the conversation, while you still have their words. What they said and what they asked for are saved as a source of its own for this seat and day, and read like any document: the lines that matter are marked word for word and filed against your questions. What surprised you is yours, so it stays in your notes." }),
    boxes, field("The day of the conversation", day), privacyLine(), claudeNote(), debriefErr, h("div", { class: "row" }, debriefBtn), debriefOut, earlier);
  loadDebriefs();

  return [
    h("p", {}, h("a", { class: "link", href: "#people", text: "Back to people" })),
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: c.when }), h("h1", { text: n || c.who }), n ? h("p", { class: "muted", text: c.who }) : null, h("p", { class: "lede", text: c.why })),
    h("section", { class: "card" }, h("h3", { text: "Ask for their time" }),
      h("p", { class: "small muted", text: "Claude can draft three sentences from the role, the name, your product sentence and the topics below, and nothing else. Edit it and send it yourself." }),
      claudeReady() ? h("div", { class: "row" }, draftBtn) : claudeNote(), err, draftOut,
      field("Your request", request), h("div", { class: "row" }, h("button", { class: "btn small", type: "button", text: "Copy", onclick: () => copy(request.value, "Request copied") }))),
    h("section", { class: "card", id: "own-questions" }, h("h3", { text: "Your own questions" }),
      h("p", { class: "small muted", text: "Beside the route\u2019s questions below, write the ones you mean to ask. Claude can check them before the conversation: it points out a question that is leading, hypothetical or about the future, or that asks for an opinion where a past event would show more, and offers a rewording to consider. It quotes your words and does not change them." }),
      field("Questions you mean to ask", own, "One to a line."),
      claudeReady() ? h("div", { class: "row" }, checkBtn) : claudeNote(), checkErr, checkOut),
    h("section", { class: "card room" }, h("h3", { text: "In the room" }), h("p", { class: "small muted", text: "Say them in your own voice. Tap the circle when you have asked one." }),
      questions, h("div", { class: "note" }, h("strong", { text: "Listen for: " }), c.listenFor),
      field("Your notes", notes, "Write what they said in their words. Keep what you made of it for the answer boxes.")),
    debriefForm,
    h("section", { class: "stack" }, h("h3", { text: "Afterwards: write your own answers" }), itemList(items)),
  ];
}
