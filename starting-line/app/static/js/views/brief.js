// The brief, composed by the server from the PM's answers and position, with gaps said plainly.
// And "told and found": the day-one picture beside what has been filed since.
import { get } from "../api.js";
import { h, field, fmtDate, copy, toast } from "../dom.js";
import { S, allItems, ans, basisText, saveWorkspace } from "../state.js";

export async function viewBrief() {
  const b = await get("/brief");
  const meta = [b.audience ? "For " + b.audience : "", fmtDate(b.date), b.product].filter(Boolean).join(" · ");
  const copyBtn = h("button", { class: "btn", type: "button", text: "Copy as Markdown", onclick: async () => {
    try { copy(await get("/brief.md", { text: true }), "Brief copied"); } catch (e) { toast(e.message); }
  } });
  return [
    h("section", { class: "stack noprint" }, h("span", { class: "eyebrow", text: "Your brief" }), h("h1", { text: b.name }),
      h("p", { class: "muted", text: `Written in your words, in the order ${b.audience || "your reader"} needs them. What you do not know yet is marked, with what you will do to find out. Select a paragraph to change it.` }),
      h("div", { class: "row" }, h("a", { class: "btn", href: "/api/brief.md", download: "brief.md", text: "Download as Markdown" }), copyBtn, h("a", { href: "#told", text: "Told and found" }))),
    h("article", { class: "brief" }, h("header", {}, h("h2", { text: b.name }), h("p", { class: "basis", text: meta })),
      b.sections.map(sec => h("section", { data: { section: sec.id } }, h("h3", { text: sec.heading }),
        sec.paras.map(p => h("a", { class: "para", href: p.item_id ? "#move/" + p.item_id : "#today" }, p.text + " ", h("span", { class: "basis", text: "(" + p.basis_text + ")" }))),
        sec.gap ? [h("p", {}, h("span", { class: "gap", text: sec.gap })), h("p", { class: "lead", text: sec.lead })] : null,
        sec.to_find_out.length ? h("div", { class: "basis" }, sec.paras.length ? "Still to find out:" : "To find out:",
          h("ul", {}, sec.to_find_out.map(q => h("li", {}, h("a", { href: "#move/" + q.item_id, text: q.question }), q.waiting ? ` (waiting on ${q.waiting_on || "someone"})` : "")))) : null))),
  ];
}

export async function viewTold() {
  const earlier = await get("/workspace/day-one-history");
  const filed = allItems().filter(i => (ans(i.id).text || "").trim());
  const told = h("textarea", { class: "tall", value: S.ws.day_one || "", placeholder: "One line per thing, with who told you.", oninput: ev => saveWorkspace({ day_one: ev.target.value }) });
  return [
    h("p", {}, h("a", { class: "link", href: "#brief", text: "Back to the brief" })),
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: "Told and found" }), h("h1", { text: "What you were told, beside what you have found." }),
      h("p", { class: "muted", text: "Two columns to read side by side before a meeting. Nothing here is graded or counted." })),
    h("section", { class: "cols" },
      h("div", { class: "card" }, field("What you were told at the start", told, "If you correct it, what it said before is kept below, as it is for your answers."),
        earlier.history.length ? h("details", { id: "day-one-history" }, h("summary", { class: "small", text: "Earlier versions of what you were told" }),
          h("div", { class: "stack", style: "margin-top:10px" }, earlier.history.map(x => h("div", { class: "stack tight" },
            h("p", { class: "small muted", text: "Until " + fmtDate(x.replaced_at) }), h("p", { class: "pre", text: x.text }))),
            h("p", { class: "small muted", text: "Newest first. Edits made within ten minutes of each other are kept as one." }))) : null),
      h("div", { class: "card" }, h("h3", { text: "What you have filed since" }), filed.length
        ? filed.map(i => h("div", { class: "stack tight" }, h("a", { class: "small", href: "#move/" + i.id, text: i.question }), h("p", { class: "pre", text: ans(i.id).text.trim() }), h("p", { class: "small muted", text: basisText(ans(i.id)) })))
        : h("p", {}, h("span", { class: "gap", text: "Nothing filed yet." }), " Your answers on each move appear here."))),
  ];
}
