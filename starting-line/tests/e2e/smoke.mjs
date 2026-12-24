// End-to-end smoke: a real server (stand-in for Claude, temporary data), a real browser.
// Run from the project root:  node tests/e2e/smoke.mjs
// Needs: uv, and Playwright with chromium already installed. Nothing is sent to Claude.
import { createRequire } from "node:module";
import { spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import net from "node:net";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "../..");
const SHOTS = join(HERE, "shots");
const PASSWORD = "smoke-test-password";
const NOTE = `Kickoff meeting, 1 December.

Dana Whitfield said the booking tool must be kept running until the September budget round.

Sam Ortiz said we will deliver the offline mode by the end of March.

Priya said engineers still phone the depot because the app loses bookings without signal.

Dana Whitfield said the product is meant to be run down, not grown.

Risk: the vendor contract ends in June and nobody owns the renewal.`;
const QUOTE = "Dana Whitfield said the product is meant to be run down, not grown.";

const freePort = () => new Promise((ok, bad) => { const s = net.createServer(); s.on("error", bad); s.listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => ok(port)); }); });
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function main() {
  const port = await freePort();
  const dataDir = mkdtempSync(join(tmpdir(), "starting-line-smoke-"));
  mkdirSync(SHOTS, { recursive: true });
  const base = `http://127.0.0.1:${port}`;
  const server = spawn("uv", ["run", "uvicorn", "--factory", "app.main:create_app", "--host", "127.0.0.1", "--port", String(port)], {
    cwd: ROOT, detached: true, stdio: ["ignore", "pipe", "pipe"],
    env: { ...process.env, STARTING_LINE_FAKE_LLM: "1", DATA_DIR: dataDir, APP_PASSWORD: PASSWORD },
  });
  let serverLog = "";
  server.stdout.on("data", d => { serverLog += d; });
  server.stderr.on("data", d => { serverLog += d; });
  const stop = () => { try { process.kill(-server.pid, "SIGTERM"); } catch (e) { /* already gone */ } rmSync(dataDir, { recursive: true, force: true }); };

  let browser;
  try {
    for (let i = 0; ; i++) {
      try { if ((await fetch(base + "/api/healthz")).ok) break; } catch (e) { /* not up yet */ }
      if (i > 150 || server.exitCode !== null) throw new Error("The server did not start.\n" + serverLog);
      await sleep(200);
    }

    browser = await chromium.launch();
    const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    // The page asks Google Fonts for two typefaces. The test must not depend on the network, so answer with an empty sheet.
    await context.route(/fonts\.(googleapis|gstatic)\.com/, r => r.fulfill({ status: 200, contentType: "text/css", body: "" }));
    const page = await context.newPage();
    const problems = [];
    page.on("console", m => { if (m.type() === "error") problems.push("console: " + m.text()); });
    page.on("pageerror", e => problems.push("page error: " + e.message));
    page.on("response", r => { if (r.url().startsWith(base) && r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });

    const step = async (name, fn) => { process.stdout.write(name + " … "); await fn(); console.log("ok"); };
    const main$ = page.locator("#main");
    const saved = () => page.locator("#save").filter({ hasText: /^Saved$/ }).waitFor();
    async function shots(name) {
      await page.evaluate(() => { document.getElementById("toast").style.display = "none"; });
      for (const [w, hgt, size] of [[1280, 900, "desktop"], [400, 800, "phone"]]) {
        for (const scheme of ["light", "dark"]) {
          await page.setViewportSize({ width: w, height: hgt });
          await page.emulateMedia({ colorScheme: scheme });
          await sleep(120);
          if (size === "phone") {
            const wide = await page.evaluate(() => document.documentElement.scrollWidth);
            assert.ok(wide <= 400, `${name}: the page is ${wide}px wide at a 400px screen`);
          }
          await page.screenshot({ path: join(SHOTS, `${name}-${size}-${scheme}.png`), fullPage: true });
        }
      }
      await page.setViewportSize({ width: 1280, height: 900 });
      await page.emulateMedia({ colorScheme: "light" });
    }

    await step("sign in", async () => {
      await page.goto(base + "/");
      await page.getByLabel("Password").fill(PASSWORD);
      await page.getByRole("button", { name: "Sign in" }).click();
      await page.getByText("Where are you standing?").waitFor();
    });

    await step("set up route A", async () => {
      await page.locator('.pick button[data-route="A"]').click();
      await page.getByLabel("The product, in one sentence").fill("A booking tool for field engineers");
      await page.getByLabel("Who will you show your brief to?").fill("Dana");
      await page.getByLabel("The date you will give them your view").fill("2027-02-01");
      await page.getByRole("button", { name: "Start the route" }).click();
      await page.getByText("Your next move").first().waitFor();
      await page.getByText("You have not loaded any material yet").waitFor();
      await shots("01-today-empty");
    });

    await step("paste a meeting note and read it", async () => {
      await page.goto(base + "/#library");
      // beside both the paste box and the upload box: where the text goes, and which names to take out first
      for (const form of ["#paste-form", "#upload-form"]) assert.match(await page.locator(form + " .privacy").textContent(), /sent to the Claude API .*retention setting\. .*take out any name a person asked you to keep out/);
      await page.locator("#paste-form textarea").fill(NOTE);
      await page.locator("#paste-form").getByLabel("Title").fill("Kickoff notes");
      await page.locator("#paste-form").getByLabel("Who wrote or said it").fill("Sam Ortiz");
      await page.locator("#paste-form").getByLabel("When").fill("2026-12-01");
      await page.getByRole("button", { name: "Add to the library" }).click();
      const status = page.locator('[data-source] [data-status="read"]');
      await status.waitFor({ timeout: 15000 });
      assert.match(await status.textContent(), /All of it was read\. Nothing the stand-in returned had to be dropped\./);
      await shots("02-library");
      await page.getByRole("link", { name: "Open and see what was marked" }).click();
      await page.locator("#source-text mark").first().waitFor();
      assert.ok(await page.locator("#source-text mark").count() >= 4, "the source view marks the lines that were found");
      await shots("03-source");
    });

    await step("Today and the route say what the documents already hold", async () => {
      await page.goto(base + "/#today");
      await page.locator("#next-lines").waitFor();
      assert.match(await page.locator("#next-lines").textContent(), /Your documents already have lines on this, from \u201cKickoff notes\u201d\./);
      await page.getByText("has lines on a question you have not answered").first().waitFor();
      const stand = page.locator("textarea").first();
      await stand.fill("MY OWN WORDS: it is for field engineers.");
      await saved();
      await page.goto(base + "/#route");
      await page.locator(".items .lined").first().waitFor();
      assert.match(await page.locator(".items .lined").first().textContent(), /your documents have lines on this/);
    });

    await step("file a line the reader left unfiled against a question", async () => {
      await page.goto(base + "/#library");
      await page.getByRole("link", { name: "Open and see what was marked" }).click();
      const unfiled = page.locator("#unfiled .quote", { hasText: "we will deliver the offline mode" });
      await unfiled.waitFor();
      await unfiled.getByLabel("File this line against a question").selectOption("A2.1");
      await page.locator("#unfiled .quote", { hasText: "we will deliver the offline mode" }).waitFor({ state: "detached" });
      await page.goto(base + "/#move/A2.1");
      const filed = page.locator("#from-documents .quote", { hasText: "we will deliver the offline mode" });
      await filed.waitFor();
      await filed.getByRole("button", { name: "Not about this question" }).waitFor();
    });

    await step("open a move card and see a quote from the note", async () => {
      await page.goto(base + "/#move/A1.1");
      await page.locator("#from-documents .quote", { hasText: QUOTE }).waitFor();
      await shots("04-move");
      // a name written near the line is an attribution until the PM confirms it, in one press
      const quote = page.locator("#from-documents .quote", { hasText: QUOTE });
      assert.match(await quote.locator(".meta").textContent(), /^attributed to Dana Whitfield · /);
      await quote.getByRole("button", { name: "Confirm Dana Whitfield as the speaker" }).click();
      await page.waitForFunction(q => { const el = [...document.querySelectorAll("#from-documents .quote")].find(x => x.textContent.includes(q)); return el && /^Dana Whitfield · /.test(el.querySelector(".meta").textContent); }, QUOTE);
      assert.equal(await page.locator("#from-documents .quote", { hasText: QUOTE }).locator(".attributed").count(), 0);
    });

    await step("keep it and use it in the answer", async () => {
      const quote = page.locator("#from-documents .quote", { hasText: QUOTE });
      await quote.getByRole("button", { name: "Keep" }).click();
      await quote.getByText("Kept.").waitFor();
      await quote.getByRole("button", { name: "Use in my answer" }).click();
      const answer = page.locator("#f-answer");
      assert.ok((await answer.inputValue()).includes(`\u201c${QUOTE}\u201d (Dana Whitfield, Kickoff notes`), "the quote went into the answer with where it came from");
      await answer.focus();
      await answer.press("Control+End");
      await answer.pressSequentially("\n\nI was told on day one that it is to be grown. I need to settle this with Dana.");
      await saved();
      await page.getByRole("button", { name: "Question my answer" }).click();
      await page.getByText("Questions about your answer").waitFor();
      // the answer field was never rebuilt: it still has focus history and its text
      assert.ok((await answer.inputValue()).endsWith("settle this with Dana."));
      await page.reload();
      await page.locator("#f-answer").waitFor();
      assert.ok((await page.locator("#f-answer").inputValue()).includes("settle this with Dana."), "the answer survived a reload");
    });

    await step("ask a question", async () => {
      await page.goto(base + "/#ask");
      await page.locator("#f-question").fill("What happens to the vendor contract?");
      await page.getByRole("button", { name: "Ask", exact: true }).click();
      const chat = page.locator("[data-chat]").first();
      await chat.waitFor();
      await chat.locator(".ref").first().click();
      await chat.locator(".refpanel").first().getByText("vendor contract ends in June").waitFor();
      await chat.getByText("What was read:").waitFor();
      // the answer says how many of the lines it cites have not been reviewed
      assert.match(await chat.locator(".review-note").textContent(), /lines? from your documents/);
      await shots("05-ask");
      // a question whose words are nowhere in the material says so, and suggests other words
      await page.locator("#f-question").fill("Zebra crossings?");
      await page.getByRole("button", { name: "Ask", exact: true }).click();
      await page.locator("[data-chat] .empty-answer").first().waitFor();
      assert.match(await page.locator("[data-chat] .empty-answer").first().textContent(), /^Nothing in what you have loaded matches the words of your question\. .*try it again in the words your documents and answers would use/);
    });

    await step("draft a direction and adopt it", async () => {
      await page.goto(base + "/#direction");
      await page.locator("#draft-btn").click();
      await page.locator("#draft-notes").waitFor();
      assert.match(await page.locator("#draft-notes").textContent(), /What was read: Drafted from/);
      // made by the stand-in, and it says so: no Claude model is named as having drafted it
      assert.match(await page.locator("#draft-notes").textContent(), /This was made by the stand-in \(STARTING_LINE_FAKE_LLM=1\), not by Claude/);
      assert.match(await main$.textContent(), /drafted with the stand-in/);
      assert.doesNotMatch(await main$.textContent(), /drafted with claude-/);
      assert.match(await page.locator("#draft-notes .review-note").textContent(), /lines? from your documents that this direction cites/);
      assert.match(await main$.locator(".lede").textContent(), /A draft is Claude\u2019s until you adopt it\. Adopting is your act: read each sentence against the line it cites and change the words first\. Each citation shows where to check/);
      // while no word has been changed the page says so beside Adopt, and Adopt stays available
      assert.match(await page.locator("#untouched-note").textContent(), /You have not changed a word of this draft\./);
      assert.ok(await page.locator("#untouched-note").isVisible() && await page.locator("#adopt-btn").isEnabled());
      const first = page.locator(".dline").first();
      await first.locator(".ref").first().click();
      await first.locator(".refpanel").waitFor();
      await shots("06-direction-draft");
      const line = first.locator("textarea");
      await line.focus();
      await line.press("Control+End");
      await line.pressSequentially(" That is my reading.");
      await first.getByText("your words").waitFor();
      assert.ok(await page.locator("#untouched-note").isHidden(), "the sentence goes once a word is changed");
      await saved();
      assert.ok(await first.locator(".cited li").count() >= 1, "the cited words are shown under the drafted line");
      // what they need, in their words: the PM's own list, with an empty state that says what feeds it
      const needs = page.locator("#needs");
      await needs.getByText("Nothing is listed yet.").waitFor();
      await page.locator("#add-need").click();
      await needs.locator("textarea").fill("I need to know who is coming before I leave the depot.");
      await saved();
      assert.match(await page.locator("#replaces-note").textContent(), /This replaces what you wrote .*MY OWN WORDS: it is for field engineers\./);
      await page.locator("#adopt-btn").click();
      await page.locator("#adopted-note").waitFor();
      await page.locator("#needs").getByText("I need to know who is coming before I leave the depot.").waitFor();  // kept with the adopted version
      await page.goto(base + "/#today");
      await page.locator("textarea").first().waitFor();
      assert.match(await page.locator("textarea").first().inputValue(), /That is my reading\./, "adopting wrote the position on Today");
      await page.locator("#position-history summary").click();
      await page.locator("#position-history").getByText("MY OWN WORDS: it is for field engineers.").waitFor();
      await shots("07-today");
    });

    await step("draft a roadmap", async () => {
      await page.goto(base + "/#roadmap");
      await page.locator("#draft-btn").waitFor();
      assert.match(await page.locator("#direction-note").textContent(), /A roadmap drafted now is given the direction you adopted/);
      assert.equal(await page.locator("#before-call").count(), 0, "route A has no note about a call to make first");
      assert.match(await page.locator("#roadmap-lede").textContent(), /^Drafted from the direction you adopted, your answers and your documents\./);
      await page.locator("#draft-btn").click();
      await page.locator("#board .card").first().waitFor();
      assert.ok(await page.locator('#board [data-horizon="now"] .card').count() >= 1);
      // the roadmap says which direction it was drafted with, and keeps the two kinds apart in words
      assert.match(await page.locator("#direction-note").textContent(), /This roadmap was drafted with the direction you adopted on .* \(version 1\)\./);
      await page.locator('#board [data-horizon="now"] [data-kind="inherited"] > p.eyebrow').getByText("Inherited obligations", { exact: true }).waitFor();
      const chosen = page.locator('#board [data-horizon="next"] [data-kind="follows"]');
      await chosen.locator("> p.eyebrow").getByText("Follows from your direction", { exact: true }).waitFor();
      await chosen.locator(".cited li").first().getByText("your adopted direction, version 1").waitFor();
      // an item that rests only on a sentence of the direction which repeats a promise is an inherited obligation
      await page.locator('#board [data-horizon="next"] [data-kind="inherited"] .cited li').first().getByText("this sentence cites only a commitment already made").waitFor();
      assert.match(await page.locator("#kinds-note").textContent(), /repeats a promise and is not a choice/);
      // while no word has been changed the page says so beside Adopt, and Adopt stays available
      assert.ok(await page.locator("#untouched-note").isVisible() && await page.locator("#adopt-btn").isEnabled());
      await page.locator("#board .card").first().locator(".ref").first().click();
      await shots("08-roadmap");
      // move the first item from Now to Later, and add one of my own
      const before = await page.locator('#board [data-horizon="later"] .card').count();
      await page.locator('#board [data-horizon="now"] .card').first().getByLabel("Move to").selectOption("later");
      await page.waitForFunction(n => document.querySelectorAll('#board [data-horizon="later"] .card').length === n + 1, before);
      await page.getByRole("button", { name: "Add an item of your own to Next" }).click();
      await page.locator('#board [data-horizon="next"] .card').last().getByLabel("What it is").fill("Settle grow or run down with Dana");
      await saved();
      assert.ok(await page.locator("#untouched-note").isHidden(), "the sentence goes once the roadmap holds words of the PM's own");
      await page.reload();
      await page.locator('#board [data-horizon="next"] .card').last().getByText("your own item").waitFor();
      assert.equal(await page.locator('#board [data-horizon="later"] .card').count(), before + 1, "the move between horizons was saved");
    });

    await step("open the brief", async () => {
      await page.goto(base + "/#brief");
      await page.locator("article.brief").getByText("settle this with Dana").first().waitFor();
      await page.locator("article.brief").getByText("That is my reading.").first().waitFor();
      await shots("09-brief");
    });

    await step("the other pages open", async () => {
      await page.goto(base + "/#ledger");
      await page.locator('[data-kind="commitment"]').getByText("we will deliver the offline mode").waitFor();
      // a commitment whose date has passed stays on Today until the PM says how it turned out
      const promise = page.locator('[data-kind="commitment"] .quote', { hasText: "we will deliver the offline mode" });
      await promise.getByLabel("Due date").fill("2026-01-05");
      await promise.getByLabel("Due date").blur();
      await promise.getByLabel("How it turned out", { exact: true }).waitFor();
      await page.goto(base + "/#today");
      await page.getByText("A commitment was due on 5 Jan 2026").waitFor();
      await page.goto(base + "/#ledger");
      await page.locator('[data-kind="commitment"] .quote', { hasText: "we will deliver the offline mode" }).getByLabel("How it turned out", { exact: true }).selectOption("done");
      await page.locator('[data-outcome="done"]').waitFor();
      await page.goto(base + "/#today");
      await page.getByText("Your next move").first().waitFor();
      assert.equal(await page.getByText("A commitment was due on").count(), 0, "a line with an outcome is off Today");
      // once the date for the view has passed, the headline says when it was
      assert.equal((await page.evaluate(async () => (await fetch("/api/workspace", { method: "PUT", headers: { "X-Requested-With": "starting-line", "Content-Type": "application/json" }, body: JSON.stringify({ date: "2026-11-01" }) })).status)), 200);
      await page.reload();
      await page.locator("#headline").waitFor();
      assert.equal(await page.locator("#headline").textContent(), "Your view was due to Dana on 1 Nov 2026.");
      await page.getByRole("link", { name: "Set the next date to look again" }).waitFor();
      await page.goto(base + "/#ledger");
      await page.locator('[data-kind="commitment"]').getByText("we will deliver the offline mode").waitFor();
      await shots("10-ledger");
      await page.goto(base + "/#people");
      await page.locator('[data-mention="Dana Whitfield"]').waitFor();
      await shots("11-people");
      await page.goto(base + "/#route");
      await page.getByText("Leave these for now").waitFor();
      await page.goto(base + "/#settings");
      await page.locator("#claude-status").waitFor();
      assert.match(await page.locator("#model-line").textContent(), /are made by the stand-in, not by a Claude model/);
      assert.equal(await page.locator("#runs-notes").count(), 0, "nothing to put right where it runs, so nothing is said");
      await shots("12-settings");
      await page.goto(base + "/#person/ca-manager");
      await page.getByRole("button", { name: "Draft the request" }).click();
      await page.waitForFunction(() => document.getElementById("f-request").value.length > 20);
    });

    await step("file a decision of your own and say how it turned out", async () => {
      await page.goto(base + "/#ledger");
      const own = page.locator("#own-decisions");
      await own.getByText("You have not filed a decision of your own yet.").waitFor();
      await own.getByLabel("What was decided").fill("We keep the booking tool running and add nothing new until September.");
      await own.getByLabel("Decided on").fill("2026-01-02");
      await own.getByLabel("Look again on (optional)").fill("2026-01-05");
      await own.getByRole("button", { name: "Put it on the ledger" }).click();
      await own.locator("[data-decision]").getByText("You decided this on 2 Jan 2026.").waitFor();
      await page.goto(base + "/#today");
      await page.getByText("You decided on 2 Jan 2026: \u201cWe keep the booking tool running").waitFor();
      await page.goto(base + "/#ledger");
      await page.locator("#own-decisions [data-decision]").getByLabel("How it turned out", { exact: true }).selectOption("done");
      await page.locator('#own-decisions [data-outcome="done"]').waitFor();
      await page.goto(base + "/#today");
      await page.getByText("Your next move").first().waitFor();
      assert.equal(await page.getByText("You decided on 2 Jan 2026").count(), 0, "a decision with an outcome is off Today");
      // a move card files one too, and shows it
      await page.goto(base + "/#move/A1.1");
      await page.locator("#decide-box summary").click();
      await page.locator("#decide-box").getByLabel("What was decided").fill("I will ask Dana which of the two it is before I plan anything.");
      await page.locator("#decide-box").getByRole("button", { name: "Put it on the ledger" }).click();
      await page.locator("#own-decision [data-decision]").getByText("I will ask Dana which of the two it is").waitFor();
    });

    await step("check my own questions and debrief after the conversation", async () => {
      await page.goto(base + "/#person/ca-manager");
      await page.locator("#f-own-questions").fill("Would you use it if it had reminders?\nWhen did you last miss a booking, and what did you do?");
      await saved();
      await page.getByRole("button", { name: "Check my questions" }).click();
      const check = page.locator("#question-check");
      await check.getByText("This asks what they would do, not what they did.").waitFor();
      await check.getByText("A question to consider in its place:").waitFor();
      await check.locator('[data-comments="0"]').getByText("Nothing was raised about this one.").waitFor();
      assert.equal(await page.locator("#f-own-questions").inputValue(), "Would you use it if it had reminders?\nWhen did you last miss a booking, and what did you do?", "the PM's questions are not changed");
      // the debrief: three prompts, the privacy line, saved as a source for this seat and read
      const form = page.locator("#debrief-form");
      assert.match(await form.locator(".privacy").textContent(), /sent to the Claude API .*take out any name a person asked you to keep out/);
      await form.getByLabel("What did they say?").fill("Dana Whitfield said the depot will be told about the run-down in February.");
      await form.getByLabel("What did they ask you for?").fill("Dana Whitfield asked for a list of the depots still on paper.");
      await form.getByLabel("What surprised you?").fill("I think she would rather it were switched off.");
      await form.getByLabel("The day of the conversation").fill("2026-12-10");
      await form.getByRole("button", { name: "Save the debrief and read it" }).click();
      await page.locator("#debrief-out").getByText("Saved to the library as").waitFor();
      // what surprised the PM is their reading: it goes to their notes for the seat, not into the source
      await page.locator("#debrief-kept").getByText("It is in your notes for this seat.").waitFor();
      assert.match(await page.locator(".room textarea").inputValue(), /What surprised me, 10 Dec 2026: I think she would rather it were switched off\./);
      await page.locator("#debriefs").getByText("Debrief: Your line manager, 10 Dec 2026", { exact: true }).waitFor();
      await page.locator("#debriefs").getByText("All of it was read.").waitFor({ timeout: 15000 });
      await page.goto(base + "/#ledger");
      await page.locator('[data-kind="request"]').getByText("asked for a list of the depots still on paper").waitFor();
      await shots("13-ledger-own");
      await page.goto(base + "/#person/ca-manager");
      await page.locator("#debriefs").getByText("Debrief: Your line manager, 10 Dec 2026", { exact: true }).waitFor();
      await shots("14-person");
      // the debrief's own page: the PM's notes of a conversation, with no author, the day said once, and none of their reading
      await page.locator("#debriefs a").first().click();
      await page.locator("#debrief-note").waitFor();
      const debriefPage = await main$.textContent();
      assert.match(debriefPage, /Your notes of a conversation with Your line manager · 10 Dec 2026/);
      assert.doesNotMatch(debriefPage, /rather it were switched off|What surprised you\?|10 Dec 2026 · 10 Dec 2026/);
      assert.match(debriefPage, /Underlined lines are the ones the stand-in marked\./);
    });

    await step("sign out, and a copy of the cookie stops working", async () => {
      const cookie = (await context.cookies()).find(c => c.name === "sl_session");
      const withCopy = () => fetch(base + "/api/workspace", { headers: { Cookie: `sl_session=${cookie.value}` } }).then(r => r.status);
      assert.equal(await withCopy(), 200);
      await page.goto(base + "/#settings");
      await page.getByRole("button", { name: "Sign out" }).click();
      await page.getByLabel("Password").waitFor();
      assert.equal(await withCopy(), 401, "the session was ended on the server, not only in the browser");
      // a wrong password is answered and the right one then signs in at once (the one 401 here is meant)
      const before = problems.length;
      await page.getByLabel("Password").fill("not the password");
      await page.getByRole("button", { name: "Sign in" }).click();
      await page.getByText("That password is not right.").waitFor();
      assert.ok(problems.splice(before).every(p => /401/.test(p)), "only the wrong password was refused");
      await page.getByLabel("Password").fill(PASSWORD);
      await page.getByRole("button", { name: "Sign in" }).click();
      await page.locator("#main").getByRole("heading", { name: "Settings" }).waitFor();
    });

    assert.deepEqual(problems, [], "no console errors, page errors or failed requests");
    console.log("\nSmoke passed. Screenshots are in " + SHOTS);
  } catch (e) {
    console.error("\nSMOKE FAILED\n" + (e && e.stack || e));
    if (serverLog) console.error("\n--- server log (tail) ---\n" + serverLog.split("\n").slice(-25).join("\n"));
    process.exitCode = 1;
  } finally {
    if (browser) await browser.close();
    stop();
  }
}

main();
