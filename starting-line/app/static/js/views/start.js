// Start and setup: which starting line, the product in a sentence, who the brief is for and when.
import { put } from "../api.js";
import { h, field, act, errorLine } from "../dom.js";
import { S, started } from "../state.js";

export function viewStart(ctx) {
  const c = S.content, ws = S.ws || {}, isSetup = started();
  let pick = ws.route || null;
  const formHolder = h("div", {});
  const picker = h("section", { class: "pick" }, c.routes.map(r => h("button", { type: "button", "aria-pressed": String(pick === r.id), data: { route: r.id }, onclick: () => choose(r.id) },
    h("span", { class: "eyebrow", text: "Starting line " + r.id }), h("h3", { text: r.name }), h("span", { class: "small", text: r.startingLine }), h("span", { class: "small muted", text: r.promise }))));

  const product = h("input", { type: "text", maxlength: 240, value: ws.product || "", name: "product" });
  const audience = h("input", { type: "text", maxlength: 120, value: ws.audience || "", name: "audience" });
  const date = h("input", { type: "date", value: ws.date || "", name: "date" });
  const told = h("textarea", { name: "day_one", placeholder: "One line per thing, with who told you. Paste a handover note if you have one.", value: ws.day_one || "" });
  const err = errorLine();
  const submit = h("button", { class: "btn primary", type: "submit", text: isSetup ? "Save setup" : "Start the route" });
  const form = h("form", { class: "card", onsubmit: ev => {
    ev.preventDefault();
    act(submit, "Saving…", async () => {
      const saved = await put("/workspace", { route: pick, product: product.value.trim(), audience: audience.value.trim(), date: date.value, day_one: told.value });
      S.ws = saved;
      ctx.go("today");
    }, err);
  } },
    field("The product, in one sentence, as you would describe it today", product, "A rough sentence is fine. You will watch it change."),
    field("Who will you show your brief to?", audience, "A real person: your sponsor, your manager, the team."),
    field("The date you will give them your view", date, "That meeting is the deadline everything builds toward."),
    field("What you have been told so far (optional)", told, "Kept as your day-one picture, so you can later read it beside what you found."),
    err,
    h("div", { class: "row" }, submit, isSetup ? h("a", { class: "btn", href: "#today", text: "Cancel" }) : null),
    isSetup && ws.route ? h("p", { class: "small muted", text: "Changing your starting line keeps everything you wrote. Answers belong to the questions of the route they were written on. Lines from your documents stay filed against the old route\u2019s questions: read a source again in the library to file it against the new ones." }) : null,
    h("p", { class: "small muted", text: "This workspace is yours alone. What you write is kept on the machine that runs Starting Line. Documents you ask it to read, and the answers a question or a draft is built from, are sent to the Claude API and kept there under your Anthropic account\u2019s retention setting." }));

  function choose(id) {
    pick = id;
    picker.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.route === id)));
    if (!formHolder.firstChild) { formHolder.append(form); product.focus(); }
  }
  if (pick) formHolder.append(form);

  return [
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: isSetup ? "Setup" : "Where are you standing?" }),
      h("h1", { text: c.tool.oneLine.split(":")[0] + "." }), h("p", { class: "lede", text: c.tool.analogy })),
    picker, formHolder,
  ];
}
