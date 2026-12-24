// Ask: a question over the material, answered only from it, every line with its passages.
import { get, post } from "../api.js";
import { h, field, fmtDate, act, errorLine } from "../dom.js";
import { claudeReady } from "../state.js";
import { refsRow, claudeNote, provenance } from "../parts.js";

function chatNode(c) {
  return h("article", { class: "card", data: { chat: c.id } }, h("div", { class: "stack tight" }, h("span", { class: "eyebrow", text: "You asked · " + fmtDate(c.created_at) }), h("h3", { text: c.question })),
    c.covered && c.answer.length
      ? h("div", {}, c.answer.map(line => h("div", { class: "dline" }, h("p", { class: "text", text: line.text }), refsRow(line, { shown: true }))))
      : c.matched === false
        ? h("p", { class: "empty-answer" }, h("span", { class: "gap", text: "Nothing in what you have loaded matches the words of your question." }), " The search looks for the words themselves, so try it again in the words your documents and answers would use. Nothing was made up to fill the gap.")
        : h("p", { class: "empty-answer" }, h("span", { class: "gap", text: "Passages matched the words of your question, but none of them answers it." }), " Try it in other words. Nothing was made up to fill the gap. If someone could answer it, that is a question for a conversation."),
    c.removed_count ? provenance(c.removed_count, c.context_note, "sentence", c.review && c.review.sentence)
      : [c.review && c.review.sentence ? h("p", { class: "small review-note", text: c.review.sentence }) : null, h("p", { class: "small muted", text: "What was read: " + c.context_note })]);
}

export async function viewAsk() {
  const { chats } = await get("/chats");
  const list = h("div", { class: "stack loose", id: "chats" }, chats.map(chatNode));
  const empty = h("p", { class: "small muted", hidden: chats.length > 0, text: "Earlier questions and their answers are kept here." });
  const q = h("textarea", { id: "f-question", maxlength: 2000, style: "min-height:70px", placeholder: "For example: what has been promised to the operations team, and by when?" });
  const err = errorLine();
  const btn = h("button", { class: "btn primary", type: "submit", text: "Ask" });
  const form = h("form", { class: "card", onsubmit: ev => {
    ev.preventDefault();
    if (!q.value.trim()) { err.textContent = "Write a question first."; err.hidden = false; return; }
    act(btn, "Searching your material…", async () => {
      const chat = await post("/ai/ask", { question: q.value.trim() });
      list.prepend(chatNode(chat)); empty.hidden = true; q.value = "";
    }, err);
  } }, field("Your question", q, "Your library and your answers are searched for the words of the question. The closest passages go to Claude, which may answer only from them. Each citation shows where to check. It does not prove the sentence follows from it."), err,
    claudeReady() ? h("div", { class: "row" }, btn) : claudeNote());
  return [
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: "Ask" }), h("h1", { text: "Ask your material a question." }),
      h("p", { class: "lede", text: "The answer is built only from what you loaded and what you wrote. Select a source under any line to read the passage it came from. If nothing you loaded matches the words of your question, it says so." })),
    form, list, empty,
  ];
}
