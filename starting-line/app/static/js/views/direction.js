// Direction: a draft from the PM's answers and documents, every line with what it cites.
// The PM edits the words and adopts it as where they stand.
import { h, autoGrow } from "../dom.js";
import { refsRow } from "../parts.js";
import { loadVersions, saveDraft, draftControls, versionBar, sinceAdopted, adoptControls, draftNotes, DRAFT_RULE } from "./distill.js";

export async function viewDirection(ctx) {
  const { versions, current: d } = await loadVersions("direction", ctx.arg);
  const head = h("section", { class: "stack" }, h("span", { class: "eyebrow", text: "Direction" }), h("h1", { text: "Where the value is, and what you will do about it." }),
    h("p", { class: "lede", text: "Drafted from your own answers and the lines filed from your documents. " + DRAFT_RULE + " Change them until you would say them aloud, then adopt it." }));
  if (!d) {
    return [head, h("p", {}, h("span", { class: "gap", text: "No direction has been drafted yet." }), " It is drafted from the answers on your route and the lines filed from what you loaded, the ones you kept first, so it is worth a few of each first."), draftControls("direction", ctx, false)];
  }
  const editable = d.status === "draft";
  const sections = d.content.sections;
  const content = () => ({ sections: Object.fromEntries(Object.entries(sections).map(([k, lines]) => [k, lines.filter(l => l.text.trim()).map(l => ({ text: l.text, refs: l.refs || [] }))])), gaps: d.content.gaps });
  // Said beside Adopt while every line is still as Claude drafted it. A sentence, never a lock.
  const untouched = h("p", { class: "small", id: "untouched-note", hidden: true, text: "You have not changed a word of this draft. Read each sentence against the line it cites before you adopt it. If you adopt it as it is, these words become where you stand." });
  const mark = () => { const all = Object.values(sections).flat(); untouched.hidden = !editable || !all.length || all.some(l => l.origin !== "drafted"); };
  const save = now => { mark(); return saveDraft(d, content, null, now); };

  function lineNode(name, line) {
    if (!editable) return h("div", { class: "dline" }, h("p", { class: "text", text: line.text }), refsRow(line, { shown: true }));
    const drafted = line.origin === "drafted" ? line.text : null;
    const mine = h("span", { class: "mine", text: "your words", hidden: line.origin !== "mine" });
    const node = h("div", { class: "dline" });
    const ta = autoGrow(h("textarea", { class: "line", rows: 1, value: line.text, "aria-label": "A line of your direction", oninput: ev => {
      line.text = ev.target.value;
      line.origin = drafted !== null && line.text.trim() === drafted.trim() ? "drafted" : "mine";
      mine.hidden = line.origin !== "mine";
      save();
    } }));
    node.append(ta, refsRow(line, { shown: true }), h("div", { class: "row" }, mine,
      h("button", { class: "link small plain", type: "button", text: "Remove this line", onclick: () => { sections[name].splice(sections[name].indexOf(line), 1); node.remove(); save(true); } })));
    return node;
  }

  const cards = Object.entries(d.section_names).map(([name, title]) => {
    const lines = sections[name] || (sections[name] = []);
    const body = h("div", {}, lines.map(l => lineNode(name, l)));
    const empty = h("p", { class: "small muted", hidden: lines.length > 0, text: "Nothing in your material speaks to this yet." });
    return h("section", { class: "card", data: { section: name } }, h("h3", { text: title }), empty, body,
      editable ? h("div", { class: "row" }, h("button", { class: "link small plain", type: "button", text: "Add a line of your own", onclick: () => {
        const line = { text: "", refs: [], origin: "mine", rests_on: [], cited: [] };
        lines.push(line); empty.hidden = true;
        const node = lineNode(name, line); body.append(node); node.querySelector("textarea").focus();
      } })) : null);
  });

  const gaps = d.content.gaps || [];
  mark();
  return [
    head, draftControls("direction", ctx, true),
    versionBar("direction", versions, d), sinceAdopted(d, "direction"), draftNotes(d, "sentence"),
    cards,
    gaps.length ? h("section", { class: "stack" }, h("h3", { text: "What your material does not answer yet" }),
      h("ul", { class: "sentences" }, gaps.map(g => h("li", {}, h("a", { href: g.link }, h("span", { class: "when", text: g.text }), g.question))))) : null,
    adoptControls(d, "direction", ctx, "Adopt as where I stand", "Adopting keeps this version as a record and writes it into \u201cWhere you stand\u201d on Today and in your brief.", untouched),
  ];
}
