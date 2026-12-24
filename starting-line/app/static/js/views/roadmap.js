// Roadmap: Now, Next, Later. Each item says who it is for, what changes, and why, with the
// passages it rests on. The PM edits, moves, reorders, removes and adds their own.
import { h, fill, field, autoGrow } from "../dom.js";
import { refsRow } from "../parts.js";
import { loadVersions, saveDraft, draftControls, versionBar, sinceAdopted, adoptControls, draftNotes } from "./distill.js";

const HORIZONS = [["now", "Now"], ["next", "Next"], ["later", "Later"]];

export async function viewRoadmap(ctx) {
  const { versions, current: d } = await loadVersions("roadmap", ctx.arg);
  const head = h("section", { class: "stack" }, h("span", { class: "eyebrow", text: "Roadmap" }), h("h1", { text: "What comes now, next and later, and why." }),
    h("p", { class: "lede", text: "Drafted from your answers and documents. Each item carries its reasons and the passages behind them. Move things, rewrite them, remove them, add your own, then adopt it." }));
  if (!d) {
    return [head, h("p", {}, h("span", { class: "gap", text: "No roadmap has been drafted yet." }), " It is drafted from the answers on your route and the lines kept from your library."), draftControls("roadmap", ctx, false)];
  }
  const editable = d.status === "draft";
  const hz = d.content.horizons;
  let edits = 0;
  const content = () => ({ horizons: Object.fromEntries(HORIZONS.map(([k]) => [k, (hz[k] || []).map(i => ({
    id: i.id, title: i.title, for_whom: i.for_whom, outcome: i.outcome, why: (i.why || []).filter(l => l.text.trim()).map(l => ({ text: l.text, refs: l.refs || [] })),
    open_questions: (i.open_questions || []).map(o => o.item_id || o) }))])) });
  // An item the PM adds gets its id from the server. Take ids back by position unless something moved meanwhile.
  const save = now => { const at = ++edits; return saveDraft(d, content, saved => {
    if (at !== edits) return;
    for (const [k] of HORIZONS) { const titled = (hz[k] || []).filter(i => i.title.trim()); (saved.content.horizons[k] || []).forEach((s, n) => { if (titled[n]) titled[n].id = s.id; }); }
  }, now); };

  const board = h("div", { class: "stack loose", id: "board" });
  function draw(focusKey) {
    fill(board, ...HORIZONS.map(([k, title]) => {
      const items = hz[k] || (hz[k] = []);
      return h("section", { class: "horizon", data: { horizon: k } }, h("h2", { text: title }),
        items.length ? items.map(i => itemNode(k, i)) : h("p", { class: "small muted", text: "Nothing here." }),
        editable ? h("div", { class: "row" }, h("button", { class: "link small plain", type: "button", data: { focus: "add-" + k }, text: `Add an item of your own to ${title}`, onclick: () => {
          const item = { id: null, title: "", for_whom: "", outcome: "", why: [], open_questions: [], origin: "mine", rests_on: [], fresh: true };
          items.push(item); draw(); const el = board.querySelector(`[data-horizon="${k}"] .card:last-of-type input`); if (el) el.focus();
        } })) : null);
    }));
    if (focusKey) { const el = board.querySelector(`[data-focus="${focusKey}"]`); if (el) el.focus(); }
  }
  function structural(focusKey) { draw(focusKey); save(true); }

  function itemNode(k, item) {
    const items = hz[k], n = items.indexOf(item), key = item.id || "new" + n;
    const why = (item.why || []).map(l => h("div", { class: "dline" }, h("p", { class: "text", text: l.text }), refsRow(l, { shown: true }),
      editable ? h("div", { class: "row" }, h("button", { class: "link small plain", type: "button", text: "Remove this reason", onclick: () => { item.why.splice(item.why.indexOf(l), 1); structural(); } })) : null));
    const opens = (item.open_questions || []).filter(o => o.question);
    const openList = opens.length ? h("p", { class: "small" }, "Still open: ", opens.map((o, i) => [i ? "; " : "", h("a", { href: o.link, text: o.question })])) : null;
    const mine = item.origin === "mine" ? h("span", { class: "mine", text: "your own item" }) : null;
    if (!editable) {
      return h("div", { class: "card", data: { item: key } }, h("div", { class: "row between" }, h("h3", { text: item.title }), mine),
        item.for_whom ? h("p", {}, h("strong", { text: "For: " }), item.for_whom) : null, item.outcome ? h("p", {}, h("strong", { text: "What changes: " }), item.outcome) : null,
        why.length ? h("div", {}, why) : h("p", { class: "small muted", text: "No reason from the material is attached." }), openList);
    }
    const set = name => ev => { item[name] = ev.target.value; save(); };
    const reason = autoGrow(h("textarea", { class: "line", rows: 1, placeholder: "Add a reason in your own words", "aria-label": "A reason of your own", onchange: ev => {
      const text = ev.target.value.trim(); if (!text) return;
      item.why.push({ text, refs: [], rests_on: [], cited: [], origin: "mine" }); structural();
    } }));
    const move = h("select", { "aria-label": "Move to", data: { focus: "move-" + key }, onchange: ev => { items.splice(n, 1); hz[ev.target.value].push(item); structural("move-" + key); } },
      HORIZONS.map(([hk, ht]) => h("option", { value: hk, text: hk === k ? ht : "Move to " + ht })));
    move.value = k;
    const shift = by => () => { items.splice(n, 1); items.splice(n + by, 0, item); structural((by < 0 ? "up-" : "down-") + key); };
    return h("div", { class: "card", data: { item: key } },
      field("What it is", h("input", { type: "text", maxlength: 300, value: item.title, oninput: set("title"), placeholder: "An item is saved once it has a title" })),
      h("div", { class: "cols" }, field("For whom", h("input", { type: "text", maxlength: 300, value: item.for_whom, oninput: set("for_whom") }), item.origin === "drafted" && !item.for_whom ? "Left empty: the passages cited do not name anyone." : null),
        field("What changes for them", h("input", { type: "text", maxlength: 600, value: item.outcome, oninput: set("outcome") }))),
      h("div", { class: "stack tight" }, h("span", { class: "eyebrow", text: "Why" }), why.length ? h("div", {}, why) : h("p", { class: "small muted", text: "No reason from the material is attached. This item rests on your say-so." }), reason),
      openList,
      h("div", { class: "bar" }, mine, move,
        h("button", { class: "btn small", type: "button", text: "Up", disabled: n === 0, data: { focus: "up-" + key }, onclick: shift(-1) }),
        h("button", { class: "btn small", type: "button", text: "Down", disabled: n === items.length - 1, data: { focus: "down-" + key }, onclick: shift(1) }),
        h("button", { class: "link small plain", type: "button", text: "Remove this item", onclick: () => { items.splice(n, 1); structural(); } })));
  }
  draw();

  return [
    head, draftControls("roadmap", ctx, true),
    versionBar("roadmap", versions, d), sinceAdopted(d, "roadmap"), draftNotes(d, "line"),
    board,
    adoptControls(d, "roadmap", ctx, "Adopt this roadmap", "Adopting keeps this version as a record. Later drafts are shown beside what has been loaded or changed since."),
  ];
}
