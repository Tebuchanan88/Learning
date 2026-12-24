// The library: add material by pasting or uploading, and see in words what has been read.
import { get, post } from "../api.js";
import { h, fill, field, fmtDate, act, errorLine, plural, toast } from "../dom.js";
import { claudeReady } from "../state.js";
import { SOURCE_KIND, claudeNote, maker, titleDate } from "../parts.js";

/** The state of a source as a sentence. */
export function statusWords(s) {
  const dropped = s.dropped_count ? ` ${s.dropped_count} ${plural(s.dropped_count, "line or name", "lines or names")} ${maker(s.read_note || "")} returned ${s.dropped_count === 1 ? "was" : "were"} not in the text word for word${s.seat_id ? ", or took in one of the app\u2019s own prompts," : ""} and ${s.dropped_count === 1 ? "was" : "were"} dropped.` : "";
  if (s.status === "pending") return "Added, not read yet." + (s.chunks_total > 1 ? ` It is long: it will be read in ${s.chunks_total} parts, each one a request to Claude.` : "");
  if (s.status === "reading") return (s.chunks_total > 1 ? `Reading part ${Math.min(s.chunks_done + 1, s.chunks_total)} of ${s.chunks_total}…` : "Reading…") + dropped;
  if (s.status === "read") return `Read on ${fmtDate(s.read_at)}. ` + (s.chunks_total > 1 ? `All ${s.chunks_total} parts were read.` : "All of it was read.") + (dropped || ` Nothing ${maker(s.read_note || "")} returned had to be dropped.`);
  const reason = s.error ? s.error.replace(/\.?$/, ".") + " " : "";
  return `Could not be read in full. ${reason}${s.chunks_done} of ${s.chunks_total} ${plural(s.chunks_total, "part")} ${s.chunks_done === 1 ? "was" : "were"} read; the rest was not.` + dropped;
}

/** Said beside every place text is loaded: where it goes, and what to take out first. */
export const privacyLine = () => h("p", { class: "small privacy", text: "What you load is sent to the Claude API when it is read, and is kept there under your Anthropic account\u2019s retention setting. Before you load anything, take out any name a person asked you to keep out." });

export const readLabel = s => s.status === "pending" ? "Read it" : s.status === "failed" ? "Try again" : "Read it again";
export const LONG_PARTS = 20;   // more parts than this are not read without a yes (the server asks too)

export async function startRead(id, confirmLong) { return post("/sources/" + id + "/read", confirmLong ? { confirm_long: true } : {}); }

/**
 * The controls for reading one source: read / try again / read again, a yes for a long one, and stop.
 * `onChange(source)` is called with the source as the server now has it.
 */
export function readControls(s, onChange) {
  const err = errorLine();
  if (!claudeReady()) return [err];
  if (s.status === "reading") {
    const stop = h("button", { class: "btn small", type: "button", text: s.stopping ? "Stopping after this part…" : "Stop reading", disabled: !!s.stopping, data: { stop: s.id } });
    stop.addEventListener("click", () => act(stop, "Stopping…", async () => { onChange(await post("/sources/" + s.id + "/stop")); }, err));
    return [stop, err];
  }
  const btn = h("button", { class: "btn small", type: "button", text: readLabel(s), data: { read: s.id } });
  const yes = h("button", { class: "btn small", type: "button", text: "Yes, read all of it", hidden: true });
  const ask = h("p", { class: "small", hidden: true });
  const go = (button, confirmLong) => act(button, "Starting…", async () => {
    try { onChange(await startRead(s.id, confirmLong)); }
    catch (e) { if (e.code !== "confirm_long") throw e; ask.textContent = e.message; ask.hidden = false; yes.hidden = false; yes.focus(); }
  }, err);
  btn.addEventListener("click", () => go(btn, false));
  yes.addEventListener("click", () => go(yes, true));
  return [btn, yes, ask, err];
}

export async function viewLibrary(ctx) {
  const { sources } = await get("/sources");
  const byId = new Map(sources.map(s => [s.id, s]));
  const list = h("ul", { class: "filelist" });
  const result = h("div", { class: "stack", role: "status" });
  const readNow = h("input", { type: "checkbox", checked: claudeReady(), disabled: !claudeReady(), id: "read-now" });

  function row(s) {
    const status = h("p", { class: s.status === "failed" ? "warnbox" : "small", data: { status: s.status }, text: statusWords(s) });
    const [first, ...rest] = readControls(s, fresh => { Object.assign(s, fresh); draw(); poll(); });
    return h("li", { class: "card", data: { source: s.id } },
      h("div", { class: "stack tight" }, h("h3", {}, h("a", { href: "#library/" + s.id, text: s.title })),
        h("p", { class: "small muted" }, [s.seat_id ? "Your notes of a conversation" : SOURCE_KIND[s.kind], s.author, titleDate(s.title, fmtDate(s.occurred_on)) === s.title ? "" : fmtDate(s.occurred_on), s.filename].filter(Boolean).join(" · "),
          s.occurred_on ? null : [" · No date given. ", h("a", { href: "#library/" + s.id, text: "Set one" })])),
      status, s.note ? h("p", { class: "small muted", text: s.note }) : null, s.read_note ? h("p", { class: "small muted", text: s.read_note }) : null,
      s.check_note ? h("p", { class: "warnbox", text: s.check_note }) : null,
      h("div", { class: "row" }, h("a", { class: "btn small", href: "#library/" + s.id, text: s.status === "read" || s.status === "failed" ? "Open and see what was marked" : "Open" }), first), rest);
  }
  function draw() {
    const all = [...byId.values()].sort((a, b) => b.id - a.id);
    fill(list, ...(all.length ? all.map(row) : [h("li", {}, h("p", {}, h("span", { class: "gap", text: "Nothing loaded yet." }), " Paste the text of a document, some meeting notes or an email above, or upload the files."))]));
  }

  let timer = 0;
  function poll() {
    clearTimeout(timer);
    if (![...byId.values()].some(s => s.status === "reading")) return;
    timer = setTimeout(async () => {
      try { const fresh = await get("/sources"); if (!ctx.alive()) return; byId.clear(); fresh.sources.forEach(s => byId.set(s.id, s)); draw(); } catch (e) { /* try again on the next tick */ }
      poll();
    }, 1000);
  }
  ctx.onCleanup(() => clearTimeout(timer));

  async function added(sources) {
    for (const s of sources) byId.set(s.id, s);
    draw();
    if (!readNow.checked) return;
    for (const s of sources) {
      if (s.chunks_total > LONG_PARTS) {   // never started unasked: it is that many requests to Claude
        result.append(h("p", { class: "note", text: `\u201c${s.title}\u201d is long: ${s.chunks_total} parts, each one a request to Claude. It was added but not read. Press \u201cRead it\u201d below when you want it read.` }));
        continue;
      }
      try { Object.assign(s, await startRead(s.id)); }
      catch (e) { result.append(h("p", { class: "warnbox", text: `\u201c${s.title}\u201d was added but reading did not start. ${e.message}` })); }
    }
    draw(); poll();
  }

  // ---- paste ----
  const title = h("input", { type: "text", maxlength: 300, name: "title", placeholder: "Left empty, the first line is used" });
  const kind = h("select", { name: "kind" }, Object.entries(SOURCE_KIND).map(([k, label]) => h("option", { value: k, text: label })));
  kind.value = "meeting";
  const author = h("input", { type: "text", maxlength: 300, name: "author" });
  const date = h("input", { type: "date", name: "occurred_on" });
  const text = h("textarea", { class: "tall", name: "text", placeholder: "Paste the text here." });
  const pasteErr = errorLine();
  const pasteBtn = h("button", { class: "btn primary", type: "submit", text: "Add to the library" });
  const paste = h("form", { class: "stack", id: "paste-form", onsubmit: ev => {
    ev.preventDefault();
    fill(result, );
    act(pasteBtn, "Adding…", async () => {
      const s = await post("/sources", { title: title.value, kind: kind.value, author: author.value, occurred_on: date.value, text: text.value });
      title.value = ""; author.value = ""; date.value = ""; text.value = "";
      toast(`\u201c${s.title}\u201d was added.`);
      await added([s]);
    }, pasteErr);
  } },
    field("The text of a document, your meeting notes or an email", text),
    h("div", { class: "inline-fields" }, field("What it is", kind), field("Who wrote or said it", author), field("When", date)),
    field("Title", title), privacyLine(), pasteErr, h("div", { class: "row" }, pasteBtn));

  // ---- upload ----
  const files = h("input", { type: "file", multiple: true, name: "files", accept: ".txt,.md,.vtt,.srt,.eml,.pdf,.docx" });
  const upKind = h("select", {}, h("option", { value: "", text: "Work it out from the file" }), Object.entries(SOURCE_KIND).map(([k, label]) => h("option", { value: k, text: label })));
  const upErr = errorLine();
  const upBtn = h("button", { class: "btn", type: "submit", text: "Upload these files" });
  const upload = h("form", { class: "stack", id: "upload-form", onsubmit: ev => {
    ev.preventDefault();
    fill(result, );
    if (!files.files.length) { upErr.textContent = "Choose one or more files first."; upErr.hidden = false; return; }
    act(upBtn, "Uploading…", async () => {
      const form = new FormData();
      for (const f of files.files) form.append("files", f);
      if (upKind.value) form.append("kind", upKind.value);
      const out = await post("/sources/upload", form);
      files.value = "";
      if (out.added.length) result.append(h("p", { text: "Added: " + out.added.map(s => `\u201c${s.title}\u201d`).join(", ") + "." }));
      for (const f of out.failed) result.append(h("p", { class: "warnbox", text: `Not added: ${f.filename}. ${f.message}` }));
      await added(out.added);
    }, upErr);
  } },
    field("Files", files, "Text, Markdown, transcripts (.vtt, .srt), emails (.eml), PDF and Word (.docx). Up to 20 MB each, and up to four million characters of text in one. Only the text is kept, never the file."),
    field("What they are", upKind), privacyLine(), upErr, h("div", { class: "row" }, upBtn));

  draw(); poll();
  return [
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: "Library" }), h("h1", { text: "Hand over what you have." }),
      h("p", { class: "lede", text: "Strategy documents, meeting notes, emails. Each one is read once, the exact lines that matter are marked and filed against the questions on your route, and you decide what to keep." })),
    claudeNote(),
    h("label", { class: "row small", for: "read-now" }, readNow, h("span", { text: `Read new material straight away. Reading sends its text to Claude. A source of more than ${LONG_PARTS} parts waits for you to say so.` })),
    h("section", { class: "card" }, h("h3", { text: "Add by pasting" }), paste),
    h("section", { class: "card" }, h("h3", { text: "Add files" }), upload),
    result,
    h("section", { class: "stack" }, h("h2", { text: "What you have loaded" }), list),
  ];
}
