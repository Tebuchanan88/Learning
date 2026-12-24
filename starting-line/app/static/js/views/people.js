// People: the seats on the route, the names found in documents, and one person's page for preparing and taking notes.
import { get, post } from "../api.js";
import { h, fill, field, copy, act, errorLine, plural } from "../dom.js";
import { route, findItem, seat, seatName, saveSeat, claudeReady } from "../state.js";
import { itemList, claudeNote } from "../parts.js";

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
    const removed = out.removed ? h("p", { class: "warnbox", text: `${out.removed} ${plural(out.removed, "sentence")} Claude wrote ${out.removed === 1 ? "was" : "were"} removed: ${out.removed === 1 ? "it" : "they"} went past three sentences or carried a number that is not in your setup.` }) : null;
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

  return [
    h("p", {}, h("a", { class: "link", href: "#people", text: "Back to people" })),
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: c.when }), h("h1", { text: n || c.who }), n ? h("p", { class: "muted", text: c.who }) : null, h("p", { class: "lede", text: c.why })),
    h("section", { class: "card" }, h("h3", { text: "Ask for their time" }),
      h("p", { class: "small muted", text: "Claude can draft three sentences from the role, the name, your product sentence and the topics below, and nothing else. Edit it and send it yourself." }),
      claudeReady() ? h("div", { class: "row" }, draftBtn) : claudeNote(), err, draftOut,
      field("Your request", request), h("div", { class: "row" }, h("button", { class: "btn small", type: "button", text: "Copy", onclick: () => copy(request.value, "Request copied") }))),
    h("section", { class: "card room" }, h("h3", { text: "In the room" }), h("p", { class: "small muted", text: "Say them in your own voice. Tap the circle when you have asked one." }),
      questions, h("div", { class: "note" }, h("strong", { text: "Listen for: " }), c.listenFor),
      field("Your notes", notes, "Write what they said in their words. Keep what you made of it for the answer boxes.")),
    h("section", { class: "stack" }, h("h3", { text: "Afterwards: file what you heard" }), itemList(items)),
  ];
}
