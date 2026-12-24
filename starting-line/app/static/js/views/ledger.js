// The ledger: what was promised, decided, asked for and flagged, as quotes with their source. No totals.
import { get, patch } from "../api.js";
import { h, toast } from "../dom.js";
import { quoteCard } from "../parts.js";

const SECTIONS = [
  ["commitment", "Commitments", "What someone said will be done. Give one a date and Today tells you when it is near, and keeps telling you after the date until you say how it turned out.", true],
  ["decision", "Decisions", "What was settled, and by whom if the text says.", false],
  ["request", "Requests", "What someone asked for.", true],
  ["risk", "Risks", "What someone was worried about.", false],
];

export async function viewLedger(ctx) {
  const { statements } = await get("/statements");
  const live = statements.filter(s => s.status !== "dismissed");
  const due = s => {
    const input = h("input", { type: "date", value: s.due_on || "", "aria-label": "Due date", onchange: async ev => {
      try { Object.assign(s, await patch("/statements/" + s.id, { due_on: ev.target.value })); toast(ev.target.value ? "Due date saved." : "Due date cleared."); ctx.refresh(); }
      catch (e) { toast(e.message); }
    } });
    return [h("label", { class: "row small" }, h("span", { text: "Due" }), input), s.due_on || s.outcome ? outcome(s) : null];
  };
  // A dated line stays on Today after its date until the PM says how it turned out.
  const OUTCOMES = [["", "Not said yet"], ["done", "It happened"], ["not_done", "It did not happen"], ["dropped", "It no longer applies"]];
  const outcome = s => {
    const save = async body => { try { Object.assign(s, await patch("/statements/" + s.id, body)); toast("Saved."); ctx.refresh(); } catch (e) { toast(e.message); } };
    const pick = h("select", { "aria-label": "How it turned out" }, OUTCOMES.map(([v, label]) => h("option", { value: v, text: label })));
    pick.value = s.outcome || "";
    pick.addEventListener("change", () => save({ outcome: pick.value }));
    const note = h("input", { type: "text", maxlength: 300, value: s.outcome_note || "", placeholder: "A note, if you want one", "aria-label": "Outcome note", hidden: !s.outcome });
    note.addEventListener("change", () => save({ outcome_note: note.value }));
    return h("div", { class: "outcome", data: { outcome: s.outcome || "none" } }, h("span", { text: "How did it turn out?" }), pick, note);
  };
  const any = SECTIONS.some(([k]) => live.some(s => s.kind === k));
  return [
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: "Ledger" }), h("h1", { text: "What has been said will happen." }),
      h("p", { class: "lede", text: "Commitments, decisions, requests and risks, in the words they were written in. Dates here are yours: nothing sets one for you." })),
    !any ? h("p", {}, h("span", { class: "gap", text: "Nothing is on the ledger yet." }), " It fills from the lines marked in what you load. ", h("a", { href: "#library", text: "Add material in the library" }), ".") : null,
    SECTIONS.map(([kind, title, help, dated]) => {
      const rows = live.filter(s => s.kind === kind);
      if (!rows.length) return null;
      return h("section", { class: "card", data: { kind } }, h("div", { class: "stack tight" }, h("h2", { text: title }), h("p", { class: "small muted", text: help })),
        h("div", { class: "quotes" }, rows.map(s => quoteCard(s, { noKind: true, showItems: true, onChange: () => ctx.refresh(), extra: dated ? due : null }))));
    }),
  ];
}
