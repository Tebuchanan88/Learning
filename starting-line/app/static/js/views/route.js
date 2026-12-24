// The route: every stage and move, in the recommended order. Nothing is locked.
import { get } from "../api.js";
import { h } from "../dom.js";
import { route } from "../state.js";
import { itemList } from "../parts.js";

const splitUnlocked = t => String(t || "").split(/(?=Enough when:|You now owe:)/).map(s => s.trim()).filter(Boolean);

export async function viewRoute() {
  const r = route();
  let lined = {};
  try { lined = (await get("/statements/unreviewed")).items; } catch (e) { /* the route still shows; only the marks are missing */ }
  return [
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: "The route" }), h("h1", { text: r.name }), h("p", { class: "lede", text: r.promise }),
      h("p", { class: "small muted", text: "The order is a recommendation. Open any move, in any order, and set aside what does not apply." }),
      Object.keys(lined).length ? h("p", { class: "small muted", text: "A question is marked where your documents have lines on it that you have not kept or dismissed yet." }) : null),
    r.stages.map((s, n) => h("section", { class: "stage" },
      h("div", { class: "stagehead" }, h("span", { class: "n", text: String(n + 1) }), h("h2", { text: s.name }), h("span", {}), h("span", { class: "small muted", text: s.when })),
      h("p", { text: s.goal }),
      itemList(s.items, r.twoDayPath, lined),
      h("div", { class: "note stack" }, splitUnlocked(s.decisionUnlocked).map(x => h("p", { text: x }))))),
    h("section", { class: "stack" }, h("h3", { text: "Leave these for now" }), h("ul", { class: "stack", style: "padding-left:20px" }, r.ignoreAtFirst.map(x => h("li", { text: x })))),
  ];
}
