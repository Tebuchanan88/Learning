// Today: one next move, what needs attention, what changed, where you stand. Sentences only.
import { get } from "../api.js";
import { h, field, fmtDate, until, todayIso } from "../dom.js";
import { S, route, allItems, findItem, itemState, convFor, seatName, saveAnswer, saveWorkspace } from "../state.js";
import { itemList } from "../parts.js";

const sentenceList = rows => h("ul", { class: "sentences" }, rows.map(r => h("li", {}, h("a", { href: r.link || "#today" }, r.when ? h("span", { class: "when", text: r.when }) : null, r.sentence))));

const past = iso => iso < todayIso();

/** Once the date has passed there is nothing to count down to: say when it was. */
export function headline(ws) {
  if (!ws.audience) return "Your route.";
  if (!ws.date) return `Your view is due to ${ws.audience}.`;
  return past(ws.date) ? `Your view was due to ${ws.audience} on ${fmtDate(ws.date)}.` : `Your view is due to ${ws.audience} ${until(ws.date)}.`;
}

export async function viewToday(ctx) {
  const [today, sources, lined, earlier] = await Promise.all([get("/today"), get("/sources"), get("/statements/unreviewed"), get("/workspace/position-history")]);
  const r = route(), ws = S.ws, nx = today.next_move && findItem(today.next_move.item_id);
  let next;
  if (nx) {
    const seats = [...new Set(nx.moves.filter(x => x.kind === "ask").map(x => x.who))].map(w => { const c = convFor(w), n = c ? seatName(c) : ""; return w + (n ? " (" + n + ")" : ""); });
    next = h("div", { class: "card next" }, h("span", { class: "eyebrow", text: "Your next move · " + nx.stage.name }), h("h2", { text: nx.question }), h("p", { text: nx.why }),
      today.next_move.lines_sentence ? h("p", { class: "small", id: "next-lines", text: today.next_move.lines_sentence }) : null,
      seats.length ? h("p", { class: "small" }, h("strong", { text: "Who to see: " }), seats.join(", ")) : null,
      h("div", { class: "row" }, h("a", { class: "btn primary", href: "#move/" + nx.id, text: "Open this move" }),
        h("button", { class: "link", text: "Set aside and show the next", onclick: async () => { await saveAnswer(nx.id, { skipped: true, waiting: false }, true); ctx.refresh(); } })));
  } else {
    next = h("div", { class: "card next" }, h("span", { class: "eyebrow", text: "Your next move" }), h("h2", { text: "Every move on the route is answered, waiting or set aside." }),
      h("p", { text: `Read your brief as ${ws.audience || "your reader"} would, then go back to anything you set aside.` }), h("div", { class: "row" }, h("a", { class: "btn primary", href: "#brief", text: "Read the brief" })));
  }

  const attention = today.attention.length
    ? h("section", { class: "stack" }, h("h3", { text: "Needs your attention" }), sentenceList(today.attention))
    : null;
  const library = !sources.sources.length
    ? h("section", { class: "note stack" }, h("p", { text: "You have not loaded any material yet. Hand over the strategy documents, meeting notes and emails you have, and the exact lines that matter are filed against the questions on your route." }),
        h("div", { class: "row" }, h("a", { class: "btn small", href: "#library", text: "Add material" })))
    : null;
  const since = today.since.length
    ? h("section", { class: "stack" }, h("h3", { text: "Since you were last here" }), sentenceList(today.since.map(e => ({ sentence: e.summary, link: e.ref, when: fmtDate(e.at) }))),
        today.since_left_out ? h("p", { class: "small muted", text: "Older changes are not listed here." }) : null)
    : null;
  const waiting = allItems().filter(i => itemState(i.id).k === "waiting");

  const position = h("textarea", { value: ws.position || "", oninput: ev => saveWorkspace({ position: ev.target.value }) });
  const stand = h("section", { class: "card" },
    field("Where you stand today, in your own words", position,
      (r.id === "A" ? "Three sentences: who it is for, what it is for, and what matters most next." : "The bet in one paragraph: who has the problem, how they cope today, and why this would be better.") + " It is supposed to be mostly guesses at first. Rewrite it whenever something you learn changes it. What it said before is kept below."),
    h("p", { class: "small muted" }, "When your answers and documents have something to say, ", h("a", { href: "#direction", text: "draft a direction from them" }), " and adopt it here in your own words."),
    earlier.history.length ? h("details", { id: "position-history" }, h("summary", { class: "small", text: "Earlier versions of where you stood" }),
      h("div", { class: "stack", style: "margin-top:10px" }, earlier.history.map(x => h("div", { class: "stack tight" },
        h("p", { class: "small muted", text: "Until " + fmtDate(x.replaced_at) + (x.replaced_by ? ", when you adopted " + x.replaced_by : ", when you rewrote it") }), h("p", { class: "pre", text: x.text }))))) : null);

  return [
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: r.name }),
      h("h1", { id: "headline", text: headline(ws) }),
      h("p", { class: "muted" }, ws.date && !past(ws.date) ? fmtDate(ws.date) + " · " : "", ws.product || "", " ",
        h("a", { class: "small", href: "#setup", text: ws.date && past(ws.date) ? "Set the next date to look again" : "Change setup" }))),
    next, attention, library, since,
    waiting.length ? h("section", { class: "stack" }, h("h3", { text: "Waiting on other people" }), itemList(waiting, null, lined.items)) : null,
    stand,
    h("details", { class: "card" }, h("summary", { text: "How this works" }), h("ol", { class: "stack", style: "padding-left:20px" }, S.content.tool.howItWorks.map(x => h("li", { text: x }))), h("p", { class: "muted small", text: r.analogy })),
  ];
}
