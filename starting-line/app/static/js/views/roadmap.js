// Roadmap: Now, Next, Later. Each item says who it is for, what changes, and why, with the
// passages it cites. Inside each horizon, what follows from the adopted direction is kept apart
// from the obligations that were inherited. The PM edits, moves, reorders, removes and adds their own.
import { h, fill, field, fmtDate, autoGrow } from "../dom.js";
import { refsRow } from "../parts.js";
import { loadVersions, saveDraft, draftControls, versionBar, sinceAdopted, adoptControls, draftNotes, untouchedNote, DRAFT_RULE } from "./distill.js";

const HORIZONS = [["now", "Now"], ["next", "Next"], ["later", "Later"]];
// The kind is worked out by the server from what an item cites, unless the PM placed it themselves.
const KINDS = [["follows", "Follows from your direction"], ["inherited", "Inherited obligations"], ["untied", "Not yet tied to a direction"]];
const KIND_MINE = { follows: "I say it follows from my direction", inherited: "I say it is an inherited obligation", untied: "I say it is not yet tied to a direction" };
const KIND_ONE = { follows: "follows from your direction", inherited: "an inherited obligation", untied: "not yet tied to a direction" };

/** Route B: nothing to schedule until the go, change or stop call. Said, with the way there; drafting stays open. */
function beforeCall(standing) {
  const b = standing && standing.before_call;
  if (!b) return null;
  return h("p", { class: "note", id: "before-call" }, "On this starting line there is nothing to schedule until the go, change or stop call is made. ",
    h("a", { href: b.link, text: "Make that call first: " + b.question }),
    " You can still draft a roadmap now. Until the call has an answer, Claude is asked to keep a draft to the first version, and anything it places under Later is dropped and the draft says how many.");
}

/** Which adopted direction this roadmap follows from, or that it follows from none. */
function directionNote(d, standing) {
  const now = standing && standing.direction;
  if (!d) {
    return now
      ? h("p", { class: "small", id: "direction-note" }, "A roadmap drafted now is given ", h("a", { href: now.link, text: "the direction you adopted" }), " (version " + now.version + "), so its items can follow from it.")
      : h("p", { class: "small", id: "direction-note" }, "You have not adopted a direction, so a roadmap drafted now follows from none. ", h("a", { href: "#direction", text: "Draft and adopt a direction first" }), ", or draft the roadmap anyway.");
  }
  const from = d.content.from_direction;
  if (!from) {
    return h("p", { class: "note", id: "direction-note" }, "This roadmap follows from no adopted direction. Every item that is not an inherited obligation is marked as not yet tied to a direction. ",
      now ? ["You have adopted ", h("a", { href: now.link, text: "a direction" }), " since. Nothing in this roadmap can follow from it. Draft a new roadmap to take it in."]
        : [h("a", { href: "#direction", text: "Draft and adopt a direction" }), ", then draft the roadmap again."]);
  }
  return h("p", { class: "small", id: "direction-note" }, "This roadmap was drafted with ", h("a", { href: from.link, text: "the direction you adopted on " + fmtDate(from.adopted_at) }), " (version " + from.version + ").",
    from.newer ? [" You have adopted ", h("a", { href: from.newer.link, text: "version " + from.newer.version }), " since. Draft a new roadmap to take it in."] : null);
}

export async function viewRoadmap(ctx) {
  const { versions, current: d, standing } = await loadVersions("roadmap", ctx.arg);
  // The direction is named as a source only where there is one: the one this roadmap was drafted with, or the one a draft made now would be given.
  const withDirection = d ? !!d.content.from_direction : !!(standing && standing.direction);
  const head = h("section", { class: "stack" }, h("span", { class: "eyebrow", text: "Roadmap" }), h("h1", { text: "What comes now, next and later, and why." }),
    h("p", { class: "lede", id: "roadmap-lede", text: (withDirection ? "Drafted from the direction you adopted, your answers and your documents." : "Drafted from your answers and your documents.") + " Each item carries its reasons and the passages they cite. " + DRAFT_RULE + " Move things, rewrite them, remove them, add your own, then adopt it." }));
  if (!d) {
    return [head, beforeCall(standing), h("p", {}, h("span", { class: "gap", text: "No roadmap has been drafted yet." }),  withDirection ? " It is drafted from the direction you adopted, the answers on your route and the lines filed from what you loaded, the ones you kept first." : " It is drafted from the answers on your route and the lines filed from what you loaded, the ones you kept first."),
      directionNote(null, standing), draftControls("roadmap", ctx, false)];
  }
  const editable = d.status === "draft";
  const hz = d.content.horizons;
  let edits = 0;
  const content = () => ({ horizons: Object.fromEntries(HORIZONS.map(([k]) => [k, (hz[k] || []).map(i => ({
    id: i.id, title: i.title, for_whom: i.for_whom, outcome: i.outcome, kind_mine: i.kind_mine || "", why: (i.why || []).filter(l => l.text.trim()).map(l => ({ text: l.text, refs: l.refs || [] })),
    open_questions: (i.open_questions || []).map(o => o.item_id || o) }))])) });
  // An item the PM adds gets its id from the server. Take ids back by position unless something moved meanwhile.
  // The kind comes back too: taking a reason off an item can change what it cites, and so which group it is in.
  // Said beside Adopt while every word is still as Claude drafted it. The server works it out from what is stored.
  const untouched = untouchedNote();
  untouched.hidden = !(editable && d.untouched);
  const save = now => { const at = ++edits; return saveDraft(d, content, saved => {
    if (at !== edits) return;
    untouched.hidden = !saved.untouched;
    let regroup = false;
    for (const [k] of HORIZONS) { const titled = (hz[k] || []).filter(i => i.title.trim()); (saved.content.horizons[k] || []).forEach((s, n) => {
      const item = titled[n]; if (!item) return;
      item.id = s.id; item.kind_worked = s.kind_worked;
      if (item.kind !== s.kind) { item.kind = s.kind; regroup = true; }
    }); }
    if (regroup && now) { const el = document.activeElement; draw(el && el.dataset ? el.dataset.focus : null); }
  }, now); };

  const board = h("div", { class: "stack loose", id: "board" });
  function draw(focusKey) {
    fill(board, ...HORIZONS.map(([k, title]) => {
      const items = hz[k] || (hz[k] = []);
      // The two kinds are kept apart in words. A group with nothing in it is not shown.
      const groups = KINDS.map(([kind, label]) => [kind, label, items.filter(i => (i.kind || "untied") === kind)]).filter(g => g[2].length);
      return h("section", { class: "horizon", data: { horizon: k } }, h("h2", { text: title }),
        groups.length ? groups.map(([kind, label, list]) => h("div", { class: "stack", data: { kind } }, h("p", { class: "eyebrow", text: label }), list.map(i => itemNode(k, i))))
          : h("p", { class: "small muted", text: "Nothing here." }),
        editable ? h("div", { class: "row" }, h("button", { class: "link small plain", type: "button", data: { focus: "add-" + k }, text: `Add an item of your own to ${title}`, onclick: () => {
          const item = { id: null, title: "", for_whom: "", outcome: "", why: [], open_questions: [], origin: "mine", rests_on: [], kind: "untied", kind_worked: "untied", kind_mine: "", fresh: true };
          items.push(item); draw(); const el = board.querySelector(`[data-horizon="${k}"] [data-item="new${items.indexOf(item)}"] input`); if (el) el.focus();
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
    const placed = item.kind_mine ? h("p", { class: "small muted", text: "You placed it in this group yourself." }) : null;
    if (!editable) {
      return h("div", { class: "card", data: { item: key } }, h("div", { class: "row between" }, h("h3", { text: item.title }), mine), placed,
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
    // Which group it sits in. Left alone, the server works it out from what the reasons cite.
    const worked = item.kind_worked || "untied";
    const group = h("select", { "aria-label": "Which group", data: { focus: "group-" + key }, onchange: ev => { item.kind_mine = ev.target.value; item.kind = item.kind_mine || worked; structural("group-" + key); } },
      h("option", { value: "", text: "From what it cites: " + KIND_ONE[worked] }),
      KINDS.filter(([kind]) => kind !== "follows" || d.content.from_direction).map(([kind]) => h("option", { value: kind, text: KIND_MINE[kind] })));
    group.value = item.kind_mine || "";
    // Up and down move an item among the others of its own group.
    const same = items.filter(i => (i.kind || "untied") === (item.kind || "untied")), gi = same.indexOf(item);
    const shift = by => () => { const other = same[gi + by], at = items.indexOf(other); items[n] = other; items[at] = item; structural((by < 0 ? "up-" : "down-") + key); };
    return h("div", { class: "card", data: { item: key } },
      field("What it is", h("input", { type: "text", maxlength: 300, value: item.title, oninput: set("title"), placeholder: "An item is saved once it has a title" })),
      h("div", { class: "cols" }, field("For whom", h("input", { type: "text", maxlength: 300, value: item.for_whom, oninput: set("for_whom") }), item.origin === "drafted" && !item.for_whom ? "Left empty: the passages cited do not name anyone." : null),
        field("What changes for them", h("input", { type: "text", maxlength: 600, value: item.outcome, oninput: set("outcome") }))),
      h("div", { class: "stack tight" }, h("span", { class: "eyebrow", text: "Why" }), why.length ? h("div", {}, why) : h("p", { class: "small muted", text: "No reason from the material is attached. This item rests on your say-so." }), reason),
      openList,
      h("div", { class: "bar" }, mine, move, group,
        h("button", { class: "btn small", type: "button", text: "Up", disabled: gi === 0, data: { focus: "up-" + key }, onclick: shift(-1) }),
        h("button", { class: "btn small", type: "button", text: "Down", disabled: gi === same.length - 1, data: { focus: "down-" + key }, onclick: shift(1) }),
        h("button", { class: "link small plain", type: "button", text: "Remove this item", onclick: () => { items.splice(n, 1); structural(); } })));
  }
  draw();

  return [
    head, beforeCall(standing), draftControls("roadmap", ctx, true),
    versionBar("roadmap", versions, d), sinceAdopted(d, "roadmap"), draftNotes(d, "line"),
    directionNote(d, standing),
    h("p", { class: "small muted", id: "kinds-note", text: "Inside now, next and later, what follows from your direction is kept apart from what you inherited. An item follows from your direction when one of its reasons cites a sentence of it. It is an inherited obligation when it cites a commitment that was already made and not your direction. An item that cites neither is not yet tied to a direction. A sentence of your direction that itself cites only commitments already made repeats a promise and is not a choice, so an item that rests on such a sentence alone is shown as an inherited obligation." + (editable ? " You can place an item in another group yourself." : "") }),
    board,
    adoptControls(d, "roadmap", ctx, "Adopt this roadmap", "Adopting keeps this version as a record, each item in the group it is in now. Later drafts are shown beside what has been loaded or changed since.", untouched),
  ];
}
