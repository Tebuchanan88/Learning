// The ledger: what was promised, decided, asked for and flagged, as quotes with their source; the PM's
// own decisions; and, on the new-product starting line, what must be true and when each test falls due.
// No totals.
import { get, post, patch, put, del } from "../api.js";
import { h, field, fmtDate, toast, todayIso, act, errorLine } from "../dom.js";
import { quoteCard } from "../parts.js";

// kind, heading, help, the word on the date (null: no date on this kind)
const SECTIONS = [
  ["commitment", "Commitments", "What someone said will be done. Give one a date and Today tells you when it is near, and keeps telling you after the date until you say how it turned out.", "Due"],
  ["decision", "Decisions in your documents", "What was settled, and by whom if the text says. Give one a date to look at it again and Today tells you when that day comes, until you say how it turned out.", "Look again on"],
  ["request", "Requests", "What someone asked for.", "Due"],
  ["risk", "Risks", "What someone was worried about.", null],
];
// A dated line stays on Today after its date until the PM says how it turned out.
const OUTCOMES = [["", "Not said yet"], ["done", "It happened"], ["not_done", "It did not happen"], ["dropped", "It no longer applies"]];
const HELD = [["", "Not said yet"], ["done", "It held"], ["not_done", "It did not hold"], ["dropped", "It no longer applies"]];

/** "How did it turn out?": a choice and an optional note. `save(body)` stores {outcome} or {outcome_note}. */
function outcomeRow(row, save, options = OUTCOMES) {
  const pick = h("select", { "aria-label": "How it turned out" }, options.map(([v, label]) => h("option", { value: v, text: label })));
  pick.value = row.outcome || "";
  pick.addEventListener("change", () => save({ outcome: pick.value }));
  const note = h("input", { type: "text", maxlength: 300, value: row.outcome_note || "", placeholder: "A note, if you want one", "aria-label": "Outcome note", hidden: !row.outcome });
  note.addEventListener("change", () => save({ outcome_note: note.value }));
  return h("div", { class: "outcome", data: { outcome: row.outcome || "none" } }, h("span", { text: "How did it turn out?" }), pick, note);
}

/** The form for a decision of the PM's own. Used here and on a move card (`itemId`). `onSaved()` after it is filed. */
export function decisionForm(itemId, onSaved) {
  const text = h("textarea", { maxlength: 5000, style: "min-height:70px", placeholder: "For example: we will not take new customers onto the old import until the renewal is settled." });
  const on = h("input", { type: "date", value: todayIso() });
  const again = h("input", { type: "date" });
  const err = errorLine();
  const btn = h("button", { class: "btn small", type: "submit", text: "Put it on the ledger" });
  return h("form", { class: "stack decision-form", onsubmit: ev => {
    ev.preventDefault();
    if (!text.value.trim()) { err.textContent = "Write what was decided first."; err.hidden = false; return; }
    act(btn, "Saving…", async () => {
      await post("/decisions", { text: text.value, decided_on: on.value, look_again_on: again.value, item_id: itemId || "" });
      text.value = ""; again.value = "";
      toast("Your decision is on the ledger.");
      onSaved();
    }, err);
  } },
    field("What was decided", text, "In your own words. Yours, or one you were party to. Once filed, the words and the day stay as they are."),
    h("div", { class: "cols" }, field("Decided on", on), field("Look again on (optional)", again, "Today tells you when this day comes, until you say how it turned out.")),
    err, h("div", { class: "row" }, btn));
}

/** One of the PM's own decisions: its words, its day, the day to look again, and how it turned out. */
export function decisionCard(d, onChange) {
  const save = async body => { try { await patch("/decisions/" + d.id, body); toast("Saved."); onChange(); } catch (e) { toast(e.message); } };
  const again = h("input", { type: "date", value: d.look_again_on || "", "aria-label": "Look again on", onchange: ev => save({ look_again_on: ev.target.value }) });
  const remove = h("button", { class: "link small plain", type: "button", text: "Remove this decision", onclick: async ev => {
    if (ev.target.dataset.sure !== "1") { ev.target.dataset.sure = "1"; ev.target.textContent = "Remove it for good? Press again"; return; }
    try { await del("/decisions/" + d.id); onChange(); } catch (e) { toast(e.message); }
  } });
  return h("div", { class: "quote", data: { decision: d.id } },
    h("blockquote", { class: "pre", text: d.text }),
    h("p", { class: "meta" }, "You decided this on " + fmtDate(d.decided_on) + ".", d.item_id ? [" Filed from: ", h("a", { href: d.link, text: d.question })] : null),
    h("div", { class: "row" }, h("label", { class: "row small" }, h("span", { text: "Look again on" }), again), d.look_again_on || d.outcome ? outcomeRow(d, save, HELD) : null, remove));
}

/** Route B: the lines of the PM's own answers on what must be true, each with the date its test falls due. */
function beliefsSection(b, ctx) {
  if (!b.available) return null;
  const save = (item, e) => async body => {
    try { await put("/beliefs", { item_id: item.item_id, text: e.text, ...body }); toast("Saved."); ctx.refresh(); } catch (err) { toast(err.message); }
  };
  const any = b.items.some(i => i.entries.length);
  return h("section", { class: "card", id: "must-be-true" }, h("div", { class: "stack tight" }, h("h2", { text: "What must be true" }),
    h("p", { class: "small muted", text: "The beliefs this idea rests on and the line you set for each test, in the words of your own answers. Each line of an answer is one entry: to split them differently, put each belief on a line of its own in the answer. Give one the date its test falls due and Today tells you when it is near, until you say how it turned out." })),
    !any ? h("p", {}, h("span", { class: "gap", text: "Nothing is here yet." }), " It is built from your answers to two moves: ",
      b.items.map((i, n) => [n ? " and " : "", h("a", { href: i.link, text: i.question })]), " Answer the first to start it.") : null,
    !any ? null : b.items.map(item => h("div", { class: "stack", data: { belief: item.item_id } },
      h("p", { class: "eyebrow" }, h("a", { href: item.link, text: item.question })),
      item.entries.length ? h("div", { class: "quotes" }, item.entries.map(e => {
        const due = h("input", { type: "date", value: e.due_on || "", "aria-label": "The test falls due on", onchange: ev => save(item, e)({ due_on: ev.target.value }) });
        // A dated line whose words have left the answer: one press moves its date and outcome to the line that replaced it.
        const free = e.in_answer ? [] : item.entries.filter(x => x.in_answer && !x.due_on && !x.outcome && !x.outcome_note);
        const move = free.length ? h("select", { class: "small", "aria-label": "Move this date to a line now in your answer", onchange: async ev => {
          const to = free[Number(ev.target.value)]; if (!to) return;
          try { await post("/beliefs/move", { item_id: item.item_id, from_text: e.text, to_text: to.text }); toast("The date now sits on the line you chose."); ctx.refresh(); } catch (err) { toast(err.message); }
        } }, h("option", { value: "", text: "If you reworded it, move its date to…" }), free.map((x, n) => h("option", { value: n, text: x.text.length > 90 ? x.text.slice(0, 89) + "…" : x.text }))) : null;
        return h("div", { class: "quote", data: { inAnswer: String(e.in_answer) } }, h("blockquote", { text: e.text }),
          h("p", { class: "meta", text: e.in_answer ? "Your own answer (" + item.basis_text + ")." : "This line is no longer in your answer. Its date is kept here until you clear it, or move it to the line that replaced it." }),
          move ? h("div", { class: "row" }, move) : null,
          h("div", { class: "row" }, h("label", { class: "row small" }, h("span", { text: "The test falls due on" }), due), e.due_on || e.outcome ? outcomeRow(e, save(item, e), HELD) : null));
      })) : h("p", { class: "small" }, h("span", { class: "gap", text: "Not answered yet." }), " ", h("a", { href: item.link, text: "Open the move" }), "."))));
}

export async function viewLedger(ctx) {
  const [{ statements }, { decisions }, beliefs] = await Promise.all([get("/statements"), get("/decisions"), get("/beliefs")]);
  const live = statements.filter(s => s.status !== "dismissed");
  const dated = label => s => {
    const input = h("input", { type: "date", value: s.due_on || "", "aria-label": label === "Due" ? "Due date" : label, onchange: async ev => {
      try { Object.assign(s, await patch("/statements/" + s.id, { due_on: ev.target.value })); toast(ev.target.value ? "Date saved." : "Date cleared."); ctx.refresh(); }
      catch (e) { toast(e.message); }
    } });
    const save = async body => { try { Object.assign(s, await patch("/statements/" + s.id, body)); toast("Saved."); ctx.refresh(); } catch (e) { toast(e.message); } };
    return [h("label", { class: "row small" }, h("span", { text: label }), input), s.due_on || s.outcome ? outcomeRow(s, save, s.kind === "decision" ? HELD : OUTCOMES) : null];
  };
  const any = SECTIONS.some(([k]) => live.some(s => s.kind === k));
  return [
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: "Ledger" }), h("h1", { text: "What has been said will happen." }),
      h("p", { class: "lede", text: "Commitments, decisions, requests and risks, in the words they were written in, and the decisions you took yourself. Dates here are yours: nothing sets one for you." })),
    !any ? h("p", {}, h("span", { class: "gap", text: "Nothing from your documents is on the ledger yet." }), " That part fills from the lines marked in what you load. ", h("a", { href: "#library", text: "Add material in the library" }), ".") : null,
    SECTIONS.map(([kind, title, help, dateWord]) => {
      const rows = live.filter(s => s.kind === kind);
      if (!rows.length) return null;
      return h("section", { class: "card", data: { kind } }, h("div", { class: "stack tight" }, h("h2", { text: title }), h("p", { class: "small muted", text: help })),
        h("div", { class: "quotes" }, rows.map(s => quoteCard(s, { noKind: true, showItems: true, onChange: () => ctx.refresh(), extra: dateWord ? dated(dateWord) : null }))));
    }),
    h("section", { class: "card", id: "own-decisions" }, h("div", { class: "stack tight" }, h("h2", { text: "Your own decisions" }),
      h("p", { class: "small muted", text: "What you decided, in your words, with the day. Documents record other people\u2019s decisions; this is where yours are kept, so that you can later see what you decided and how it turned out." })),
      decisions.length ? h("div", { class: "quotes" }, decisions.map(d => decisionCard(d, () => ctx.refresh())))
        : h("p", {}, h("span", { class: "gap", text: "You have not filed a decision of your own yet." }), " File one below, or from the move card it belongs to."),
      h("details", { open: !decisions.length }, h("summary", { class: "small", text: "File a decision of your own" }), h("div", { style: "margin-top:10px" }, decisionForm("", () => ctx.refresh())))),
    beliefsSection(beliefs, ctx),
  ];
}
