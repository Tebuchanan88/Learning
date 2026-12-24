// Settings: the model, the look, a copy of everything, deleting everything, signing out.
import { get, put, post, del } from "../api.js";
import { h, field, act, errorLine, toast } from "../dom.js";
import { S, loadAll } from "../state.js";

export async function viewSettings(ctx) {
  const st = S.settings = await get("/settings");
  const claude = st.claude || {};

  const model = h("input", { type: "text", maxlength: 100, value: st.model_source === "setting" ? st.model : "", placeholder: st.env_model || st.default_model, id: "f-model" });
  const modelErr = errorLine();
  const modelBtn = h("button", { class: "btn", type: "submit", text: "Save the model" });
  const where = st.model_source === "setting" ? "set here" : st.model_source === "env" ? "set by STARTING_LINE_MODEL where the app runs" : "the default";
  const modelForm = h("form", { class: "card", onsubmit: ev => { ev.preventDefault(); act(modelBtn, "Saving…", async () => { S.settings = await put("/settings", { model: model.value.trim() }); toast("Saved."); ctx.refresh(); }, modelErr); } },
    h("h3", { text: "Claude" }),
    h("p", { class: claude.available ? "" : "warnbox", id: "claude-status", text: claude.available ? (claude.message || "Claude is ready.") : (claude.message || "No Claude credentials are configured.") }),
    // Under the stand-in no Claude model is used, so none is named as doing the work.
    h("p", { class: "small muted", id: "model-line", text: st.fake_llm ? `Reading, questions and drafts are made by the stand-in, not by a Claude model. Without it they would use ${st.model} (${where}).` : `Reading, questions and drafts use ${st.model} (${where}).` }),
    field("Use a different model", model, "A model name such as claude-opus-5-6. Leave it empty to go back to " + (st.env_model || st.default_model) + "."), modelErr, h("div", { class: "row" }, modelBtn),
    h("p", { class: "small muted", text: "What goes to Claude: the text of a source when you ask for it to be read, and the passages and answers a question or a draft is built from, with your one-sentence description of the product. A request for someone\u2019s time sends that person\u2019s name and role. A roadmap draft sends the direction you adopted. It goes to the Claude API and is kept there under your Anthropic account\u2019s retention setting. Take out any name a person asked you to keep out before you load their words. Nothing else leaves the machine this runs on." }));

  const current = () => { try { return localStorage.getItem("sl-theme") || "device"; } catch (e) { return "device"; } };
  const theme = h("div", { class: "choices" }, [["device", "Follow my device"], ["light", "Light"], ["dark", "Dark"]].map(([k, label]) =>
    h("label", {}, h("input", { type: "radio", name: "theme", value: k, checked: current() === k, onchange: () => {
      try { if (k === "device") localStorage.removeItem("sl-theme"); else localStorage.setItem("sl-theme", k); } catch (e) { /* not kept */ }
      if (k === "device") document.documentElement.removeAttribute("data-theme"); else document.documentElement.setAttribute("data-theme", k);
    } }), label)));

  const phraseWanted = (S.ws && S.ws.product && S.ws.product.trim()) || "delete everything";
  const phrase = h("input", { type: "text", autocomplete: "off", id: "f-delete" });
  const delErr = errorLine();
  const delBtn = h("button", { class: "btn danger", type: "submit", text: "Delete everything" });
  const delForm = h("form", { class: "card", onsubmit: ev => { ev.preventDefault(); act(delBtn, "Deleting…", async () => { const gone = await del("/workspace", { product: phrase.value }); await loadAll(); toast("Everything was deleted." + (gone && gone.note ? " " + gone.note : ""), gone && gone.note ? 30000 : undefined); ctx.go("setup"); }, delErr); } },
    h("h3", { text: "Delete everything" }),
    h("p", { text: "This removes your setup, every answer, every source and everything drafted from them. It cannot be undone. Download a copy first if you might want it." }),
    st.storage_note ? h("p", { class: "small muted", text: st.storage_note }) : null,
    field("To confirm, type exactly: " + phraseWanted, phrase), delErr, h("div", { class: "row" }, delBtn));

  const outErr = errorLine();
  const out = st.password_required ? h("section", { class: "card" }, h("h3", { text: "Sign out" }), h("p", { class: "small muted", text: "Signing out ends this session on the server too, so a copy of its cookie stops working. Other browsers you signed in from stay signed in." }), outErr,
    h("div", { class: "row" }, h("button", { class: "btn", type: "button", text: "Sign out", onclick: ev => act(ev.target, "Signing out…", async () => { await post("/logout"); window.dispatchEvent(new CustomEvent("sl-signed-out")); }, outErr) })))
    : h("section", { class: "card" }, h("h3", { text: "Sign out" }), h("p", { class: "small muted", text: "No password is set, so this copy only answers the machine it runs on and there is nothing to sign out of. Set APP_PASSWORD to use it from anywhere else." }));

  // Sentences about where the app runs, shown only when there is something for the owner to put right.
  const signInNotes = st.sign_in_notes || [];
  const runs = signInNotes.length || st.storage_note ? h("section", { class: "card", id: "runs-notes" }, h("h3", { text: "Where it runs" }),
    signInNotes.map(n => h("p", { class: "warnbox", text: n })),
    st.storage_note ? h("p", { class: "warnbox", id: "storage-note", text: st.storage_note }) : null) : null;

  return [
    h("section", { class: "stack" }, h("span", { class: "eyebrow", text: "Settings" }), h("h1", { text: "Settings" })),
    runs, modelForm,
    h("section", { class: "card" }, h("h3", { text: "Look" }), h("fieldset", { class: "f" }, h("legend", { text: "Light or dark" }), theme)),
    h("section", { class: "card" }, h("h3", { text: "Your data" }), h("p", { text: "Everything you have written and loaded is kept in one file on the machine that runs Starting Line. You can take a copy of all of it at any time." }),
      h("div", { class: "row" }, h("a", { class: "btn", href: "/api/export", download: "", text: "Download everything as one file" }), S.ws && S.ws.exists ? h("a", { href: "#setup", text: "Change setup" }) : null)),
    delForm, out,
  ];
}
