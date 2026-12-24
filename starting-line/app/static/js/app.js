// Boot, sign-in, navigation. Each view is a function that returns the nodes for the page.
import { get, post } from "./api.js";
import { h, fill, $, field, act, errorLine } from "./dom.js";
import { flushAll, clearStatus } from "./save.js";
import { S, loadAll, started, route } from "./state.js";
import { viewStart } from "./views/start.js";
import { viewToday } from "./views/today.js";
import { viewRoute } from "./views/route.js";
import { viewMove } from "./views/move.js";
import { viewLibrary } from "./views/library.js";
import { viewSource } from "./views/source.js";
import { viewPeople, viewPerson } from "./views/people.js";
import { viewLedger } from "./views/ledger.js";
import { viewDirection } from "./views/direction.js";
import { viewRoadmap } from "./views/roadmap.js";
import { viewAsk } from "./views/ask.js";
import { viewBrief, viewTold } from "./views/brief.js";
import { viewSettings } from "./views/settings.js";

const TABS = [["today", "Today"], ["route", "Route"], ["library", "Library"], ["people", "People"], ["ledger", "Ledger"],
  ["direction", "Direction"], ["roadmap", "Roadmap"], ["ask", "Ask"], ["brief", "Brief"], ["settings", "Settings"]];
const VIEWS = {
  setup: viewStart, today: viewToday, route: viewRoute, move: viewMove,
  library: ctx => ctx.arg ? viewSource(ctx) : viewLibrary(ctx),
  people: viewPeople, person: viewPerson, ledger: viewLedger, direction: viewDirection, roadmap: viewRoadmap,
  ask: viewAsk, brief: viewBrief, told: viewTold, settings: viewSettings,
};
const PARENT = { move: "route", person: "people", told: "brief" };

let token = 0, cleanups = [], dirty = false, signedIn = false;

function parseHash() {
  const raw = location.hash.replace(/^#/, "");
  const cut = raw.indexOf("/");
  const name = cut < 0 ? raw : raw.slice(0, cut);
  let arg = "";
  try { arg = cut < 0 ? "" : decodeURIComponent(raw.slice(cut + 1)); } catch (e) { arg = ""; }
  return [name, arg];
}

function drawNav(name) {
  const nav = $("nav");
  const tabs = started() ? TABS : TABS.filter(t => t[0] === "settings");
  fill(nav, ...(signedIn ? tabs : []).map(([k, label]) =>
    h("a", { href: "#" + k, "aria-current": (name === k || PARENT[name] === k) ? "page" : null, text: label })));
  const current = nav.querySelector('[aria-current="page"]');
  if (current && nav.scrollWidth > nav.clientWidth) current.scrollIntoView({ block: "nearest", inline: "center" });
  $("brandsub").textContent = started() && route() ? route().name : "";
}

function failure(e) {
  return h("div", { class: "card" }, h("h2", { text: "This page could not be shown" }),
    h("p", { text: e && e.message ? e.message : "Something went wrong while building this page." }),
    h("div", { class: "row" }, h("button", { class: "btn", text: "Try again", onclick: () => show() })));
}

async function show(keepScroll) {
  let [name, arg] = parseHash();
  if (!VIEWS[name]) name = "today";
  if (!started() && name !== "settings") name = "setup";
  const my = ++token, mine = [];
  const ctx = { arg, name, alive: () => my === token, refresh, onCleanup: fn => mine.push(fn), go };
  flushAll();
  let nodes;
  try { nodes = await VIEWS[name](ctx); }
  catch (e) { if (e && e.status === 401) return; nodes = failure(e); }
  if (my !== token) { mine.forEach(fn => fn()); return; }
  cleanups.forEach(fn => fn());
  cleanups = mine;
  const y = window.scrollY;
  $("main").replaceChildren(...[nodes].flat(Infinity).filter(Boolean));
  dirty = false;
  fitFields();
  drawNav(name);
  document.title = (TABS.find(t => t[0] === (PARENT[name] || name)) || ["", "Start"])[1] + " · Starting Line";
  window.scrollTo(0, keepScroll ? y : 0);
}

/** Build the page again from the record, unless the PM is typing: then wait until they leave the field. */
function refresh() {
  const a = document.activeElement;
  if (a && $("main").contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) && !/^(radio|checkbox|file)$/.test(a.type)) { dirty = true; return; }
  show(true);
}

function fitFields() { $("main").querySelectorAll("textarea").forEach(t => { if (t.fit) t.fit(); }); }

function go(hash) {
  if (location.hash === "#" + hash) show(); else location.hash = hash;
}

function viewLogin(me) {
  if (!me.password_required) {
    return h("div", { class: "card" }, h("h2", { text: "Starting Line is not open from here" }), h("p", { text: me.reason || "This copy only answers requests made on the machine it runs on." }));
  }
  const pw = h("input", { type: "password", autocomplete: "current-password", required: true });
  const err = errorLine();
  const button = h("button", { class: "btn primary", type: "submit", text: "Sign in" });
  const waiting = h("p", { class: "small muted", id: "login-waiting", hidden: true, role: "status", text: "Still waiting for the answer. After several wrong passwords, the answer to a wrong one is held back for up to a minute. The right password is answered at once." });
  const form = h("form", { class: "card", onsubmit: ev => {
    ev.preventDefault();
    // The server answers the right password at once. Only the answer to a wrong one, after several, is held back: say so while it is.
    waiting.hidden = true;
    const slow = setTimeout(() => { waiting.hidden = false; }, 1500);
    act(button, "Signing in…", async () => { await post("/login", { password: pw.value }); await boot(); }, err)
      .finally(() => { clearTimeout(slow); waiting.hidden = true; });
  } }, h("h2", { text: "Sign in" }), h("p", { class: "muted", text: "This workspace belongs to one person. Enter its password." }),
    me.reason ? h("p", { class: "warnbox", text: me.reason }) : null, field("Password", pw), err, waiting, h("div", { class: "row" }, button));
  setTimeout(() => pw.focus(), 0);
  return form;
}

async function boot() {
  const main = $("main");
  let me;
  try { me = await get("/me"); }
  catch (e) { fill(main, failure(e)); return; }
  signedIn = !!me.signed_in;
  if (!signedIn) { ++token; drawNav(""); clearStatus(); fill(main, viewLogin(me)); return; }
  try { await loadAll(); }
  catch (e) { if (e.status !== 401) fill(main, failure(e)); return; }
  seen();
  await show();
}

// Tell the server the app is in use: when it opens, every few minutes while it is in view, and when it is left.
// That is how "since you were last here" knows where the last sitting ended.
function seen(leaving) {
  if (!signedIn || !S.ws || !S.ws.exists) return;
  post("/workspace/seen", undefined, leaving ? { keepalive: true } : undefined).catch(() => {});
}
setInterval(() => { if (document.visibilityState === "visible") seen(); }, 5 * 60 * 1000);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") seen(true); });

window.addEventListener("hashchange", () => show());
window.addEventListener("resize", fitFields);
window.addEventListener("sl-signed-out", () => { if (signedIn) boot(); });
window.addEventListener("pagehide", () => { flushAll({ keepalive: true }); seen(true); });
document.addEventListener("focusout", () => { setTimeout(() => { if (dirty) refresh(); }, 0); });
document.addEventListener("click", ev => {   // the skip link must not change the route
  const a = ev.target.closest && ev.target.closest("a.skip");
  if (a) { ev.preventDefault(); $("main").focus(); }
});
boot();
