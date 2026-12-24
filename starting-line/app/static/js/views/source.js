// One source: its text with the marked lines highlighted, what was and was not read, and the lines themselves.
import { get, del, patch } from "../api.js";
import { h, fmtDate, act, errorLine, toast } from "../dom.js";
import { SOURCE_KIND, quoteCard, kindTag, claudeNote, maker, titleDate } from "../parts.js";
import { route, seatName } from "../state.js";
import { statusWords, readControls } from "./library.js";

export async function viewSource(ctx) {
  const [idPart, target] = ctx.arg.split("/");
  const s = await get("/sources/" + encodeURIComponent(idPart));

  // ---- the text, cut into plain runs and marked lines ----
  const text = h("div", { class: "sourcetext", id: "source-text" });
  const marks = new Map(), runs = [];
  let at = 0;
  for (const st of s.statements) {
    if (st.start < at || st.end <= st.start) continue;   // overlaps the line before it: listed below, not marked twice
    if (st.start > at) { const node = document.createTextNode(s.text.slice(at, st.start)); runs.push({ start: at, node }); text.append(node); }
    const mark = h("mark", { id: "m" + st.id, class: st.status === "dismissed" ? "dismissed" : "", tabindex: 0, title: "Marked as a " + st.kind + ". Select to see it in the list below." }, kindTag(st.kind), s.text.slice(st.start, st.end));
    const jump = () => focusOn(document.getElementById("st" + st.id));
    mark.addEventListener("click", jump);
    mark.addEventListener("keydown", ev => { if (ev.key === "Enter") jump(); });
    marks.set(st.id, mark); runs.push({ start: st.start, node: mark }); text.append(mark);
    at = st.end;
  }
  if (at < s.text.length) { const node = document.createTextNode(s.text.slice(at)); runs.push({ start: at, node }); text.append(node); }

  function focusOn(el) {
    if (!el) return;
    document.querySelectorAll(".target").forEach(x => x.classList.remove("target"));
    el.classList.add("target");
    el.scrollIntoView({ block: "center" });
  }
  if (target) setTimeout(() => {
    if (!ctx.alive()) return;
    if (target.startsWith("s")) focusOn(marks.get(Number(target.slice(1))));
    else if (target.startsWith("at")) {
      const n = Number(target.slice(2)), run = [...runs].reverse().find(r => r.start <= n);
      if (run) (run.node.nodeType === 1 ? run.node : run.node.parentElement).scrollIntoView({ block: run.node.nodeType === 1 ? "center" : "start" });
      if (run && run.node.nodeType === 3) { const range = document.createRange(); range.setStart(run.node, Math.min(n - run.start, run.node.length)); range.collapse(true); const box = range.getBoundingClientRect(); window.scrollTo(0, window.scrollY + box.top - 120); }
    }
  }, 60);

  // ---- status and actions ----
  const err = errorLine();
  const [readBtn, ...readRest] = readControls(s, () => ctx.refresh());
  const when = h("input", { type: "date", value: s.occurred_on || "", "aria-label": "When this is from", id: "f-occurred", onchange: async ev => {
    try { await patch("/sources/" + s.id, { occurred_on: ev.target.value }); toast(ev.target.value ? "Date saved." : "Date cleared."); ctx.refresh(); }
    catch (e) { toast(e.message); }
  } });
  const confirm = h("div", { class: "row", hidden: true }, h("span", { class: "small", text: "This removes the text, every line marked in it and any disagreement that rests on them." }));
  const reallyBtn = h("button", { class: "btn small danger", type: "button", text: "Remove it" });
  reallyBtn.addEventListener("click", () => act(reallyBtn, "Removing…", async () => {
    const out = await del("/sources/" + s.id);
    ctx.go("library");
    if (out && out.note) toast("The source was removed. " + out.note, 30000);  // what deleting could not do this time
  }, err));
  confirm.append(reallyBtn, h("button", { class: "link small plain", type: "button", text: "Keep it", onclick: () => { confirm.hidden = true; } }));
  const removeBtn = h("button", { class: "link small plain", type: "button", text: "Remove this source", onclick: () => { confirm.hidden = false; reallyBtn.focus(); } });

  if (s.status === "reading") {
    const timer = setTimeout(() => ctx.refresh(), 1000);
    ctx.onCleanup(() => clearTimeout(timer));
  }

  const list = s.statements;
  const filed = list.filter(st => st.item_ids.length || st.status === "dismissed"), unfiled = list.filter(st => !st.item_ids.length && st.status !== "dismissed");
  const cards = rows => h("div", { class: "quotes" }, rows.map(st => quoteCard(st, { showItems: true, onChange: () => ctx.refresh() })));
  // A debrief is the PM's own notes: it has no author. The seat says who the conversation was with.
  const conv = s.seat_id ? route().conversations.find(c => c.id === s.seat_id) : null;
  const withWhom = conv ? (seatName(conv) ? seatName(conv) + " (" + conv.who + ")" : conv.who) : "";
  const kindWords = s.seat_id ? "Your notes of a conversation" + (withWhom ? " with " + withWhom : "") : SOURCE_KIND[s.kind];
  const badChunks = s.chunks.filter(c => c.status === "failed" && c.error);
  return [
    h("p", {}, h("a", { class: "link", href: "#library", text: "Back to the library" })),
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: [kindWords, s.author, titleDate(s.title, fmtDate(s.occurred_on)) === s.title ? "" : fmtDate(s.occurred_on)].filter(Boolean).join(" · ") }), h("h1", { text: s.title }),
      s.seat_id ? h("p", { class: "small muted", id: "debrief-note", text: "You wrote this, so a line marked here is what you noted they said, not their own writing. The headings are the app\u2019s prompts; no line is marked on them. What surprised you is kept in your notes for the seat, not here." }) : null,
      h("p", { class: s.status === "failed" ? "warnbox" : "", id: "source-status", data: { status: s.status }, text: statusWords(s) }),
      s.status === "failed" || s.status === "read" ? null : h("p", { class: "small muted", text: s.read_extent }),
      badChunks.map(c => h("p", { class: "small muted", text: `Part ${c.idx + 1} (characters ${c.start + 1} to ${c.end}): ${c.error}` })),
      s.note ? h("p", { class: "small muted", text: "When the file was opened: " + s.note }) : null,
      s.read_note ? h("p", { class: "small muted", text: s.read_note }) : null,
      h("label", { class: "row small", for: "f-occurred" }, h("span", { text: s.occurred_on ? "When this is from" : "No date given. Lines from it show the day it was added instead. When is it from?" }), when),
      s.check_note ? h("p", { class: "warnbox", text: s.check_note }) : null,
      s.filename ? h("p", { class: "small muted", text: "From the file " + s.filename + ". Only its text is kept." }) : null,
      claudeNote(), err, h("div", { class: "row" }, readBtn, s.status === "reading" ? null : removeBtn), readRest, confirm),
    h("section", { class: "stack" }, h("h3", { text: "The text" }),
      list.length ? h("p", { class: "small muted", text: "Underlined lines are the ones " + maker(s.read_note || "") + " marked. Each is here word for word; select one to see what was done with it." })
        : h("p", { class: "small" }, h("span", { class: "gap", text: s.status === "read" ? "Nothing was marked in this text." : "Nothing is marked yet." }), s.status === "pending" ? " It has not been read." : ""),
      text),
    unfiled.length ? h("section", { class: "stack", id: "unfiled" }, h("h3", { text: "Marked, but not filed against a question" }),
      h("p", { class: "small muted", text: "These lines are on record but no move card shows them. File each against the question it helps answer, or dismiss it." }), cards(unfiled)) : null,
    filed.length ? h("section", { class: "stack" }, h("h3", { text: "What was marked" }), cards(filed)) : null,
    s.mentions.length ? h("section", { class: "stack" }, h("h3", { text: "Names written in this text" }), h("p", { text: s.mentions.join(", ") + "." }), h("p", { class: "small muted" }, "Put a name against a seat on the ", h("a", { href: "#people", text: "people page" }), ".")) : null,
  ];
}
