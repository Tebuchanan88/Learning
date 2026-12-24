// Small DOM helpers. Text always goes in as text nodes, never as HTML.

export function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k === "value") el.value = v;
    else if (k === "checked" || k === "disabled" || k === "hidden" || k === "open" || k === "multiple" || k === "required") el[k] = !!v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "data") Object.assign(el.dataset, v);
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  add(el, kids);
  return el;
}

export function add(el, kids) {
  for (const kid of kids) {
    if (kid == null || kid === false || kid === "") continue;
    if (Array.isArray(kid)) add(el, kid);
    else el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

export const $ = id => document.getElementById(id);

let fieldN = 0;
/** A labelled field. `control` is the input; `help` is one line under the label. */
export function field(label, control, help) {
  if (!control.id) control.id = "f" + (++fieldN);
  return h("div", { class: "f" }, h("label", { for: control.id, text: label }), help ? h("span", { class: "help", text: help }) : null, control);
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** "2026-12-24" or a timestamp -> "24 Dec 2026", the same form the server uses in its sentences. */
export function fmtDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ""));
  return m && MONTHS[+m[2] - 1] ? `${+m[3]} ${MONTHS[+m[2] - 1]} ${m[1]}` : "";
}

export function todayIso() {
  const d = new Date();
  return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
}

export function until(iso) {
  const n = Math.round((new Date(iso + "T00:00:00") - new Date(todayIso() + "T00:00:00")) / 864e5);
  return isNaN(n) ? "" : n === 0 ? "today" : n === 1 ? "tomorrow" : n > 1 ? "in " + n + " days" : n === -1 ? "yesterday" : (-n) + " days ago";
}

export const plural = (n, one, many) => n === 1 ? one : (many || one + "s");

let toastT = 0;
// `ms` is how long it stays: longer for a sentence the PM has to read in full.
export function toast(msg, ms = 4200) {
  const t = $("toast");
  t.textContent = msg;
  t.style.display = "block";
  clearTimeout(toastT);
  toastT = setTimeout(() => { t.style.display = "none"; }, ms);
}

export async function copy(text, ok) {
  try { await navigator.clipboard.writeText(text); toast(ok); }
  catch (e) { toast("Copying is blocked here. Select the text and copy it by hand."); }
}

/** A textarea that is as tall as its text. Call again after putting it in the page. */
export function autoGrow(ta) {
  const fit = () => { ta.style.height = "auto"; ta.style.height = (ta.scrollHeight + 2) + "px"; };
  ta.addEventListener("input", fit);
  ta.fit = fit;
  requestAnimationFrame(fit);
  return ta;
}

/** Run an action from a button: disable it, show a working label, show any error in words beside it. */
export async function act(button, busyText, fn, errorEl) {
  const label = button.textContent;
  button.disabled = true;
  if (busyText) button.textContent = busyText;
  if (errorEl) { errorEl.textContent = ""; errorEl.hidden = true; }
  try { return await fn(); }
  catch (e) {
    const msg = e && e.message ? e.message : "That did not work. Try again.";
    if (errorEl) { errorEl.textContent = msg; errorEl.hidden = false; } else toast(msg);
    return undefined;
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

export const errorLine = () => h("p", { class: "warnbox", role: "alert", hidden: true });

/** Replace what is inside an element. Unlike replaceChildren, nothing-values are skipped and lists are flattened. */
export function fill(el, ...kids) {
  el.replaceChildren();
  return add(el, kids);
}
