# Starting Line against product management methods: assessment

> **Status.** This is the assessment as first written. Since then the gaps in section 4 (items 1 to 17) and the departures in section 3 marked as mistakes or carrying a suggested addition have been addressed in the app; see `app/README-internals.md` for what changed. Nothing has yet been run against a real Claude model or used by a working product manager.

## 1. Verdict

The concepts stand up well. Where Starting Line overlaps with the established methods, it mostly agrees with them and is often more concrete, and none of the eight method families contradicted the core of either route. Its distinctive ground (taking over without authority, inherited promises, and a stated basis for every line) is ground the methods largely leave empty.

The single biggest weakness is that both routes stop at the first decision and rest that decision on a handful of watched people. Nothing checks whether the three (Route A) or the five to ten (Route B) are typical, and nothing asks which figure the organisation already judges the product by. Four lenses raised this independently. It can be fixed with questions and one-off readings of records that already exist, without a dashboard or a score.

A second, smaller pattern: the working app has drifted from its own written rules in three places (see section 3).

## 2. Where it stands on solid ground

- **Ask about the last real time, never the future, and never pitch** (B2.2, A3.2). This agrees with Torres's story-based interviewing, The Mom Test, Blank's "get out of the building" and the GOV.UK discovery guidance.
- **Watch real use instead of taking a description** (A3.2, B2.3). This agrees with Torres, Nielsen Norman Group, jobs-to-be-done practice and the new-PM onboarding guides.
- **Name what must be true, test the weakest belief first, and set the pass line beforehand** (B4.1, B4.3). This agrees with Cagan's four risks, Torres's assumption tests, Lean Startup, Bland's assumption mapping, the Strategyzer Test Card, Perri's Product Kata and GOV.UK alpha. The warning against testing feasibility first is in most of them.
- **Proof is a commitment that costs the person something** (B4.3, B1.3). This agrees with The Mom Test's three currencies, Blank's validation step, Ries's minimum viable product and Bland's evidence strength.
- **Define the "who" by a triggering situation, narrow to those who have it badly, and treat the rival as the current workaround** (B1.2, B2.4, B3.2, A3.3). This agrees with Christensen's jobs-to-be-done, Moore's beachhead, the persona critique and the Double Diamond's problem-before-solution.
- **Choose one thing, write the not-nows, and never let "backlog" or "phase two" stand in for a no** (A5.1, A5.3, A5.4, B6.1). This agrees with Rumelt's kernel, Cagan on focus, the OKR cap on objectives and Shape Up's no-gos. A5.1 and the drafted direction have the same shape as Rumelt's diagnosis, policy and coherent actions.
- **Name decision rights on day one, with one named decider** (A1.1, A1.2, B1.1, B5.1). This agrees with Watkins's expectations conversation, RACI and DACI, and Cagan's "handed a problem or a solution" test. The app is more concrete than any of them.
- **Find the people whose "no" stops things, and the rule owners, early** (A4.3, B1.4, B3.1). This agrees with Mendelow's power and interest grid, Cagan's viability risk, the SVPG product model and GOV.UK discovery.
- **One small, reversible, user-visible fix before the first stop** (A4.5). This agrees with Watkins's early wins and Kotter's short-term wins, though the fix is deliberately not tied to the direction.
- **A roadmap in three horizons with outcomes, reasons and no invented dates, and dated promises kept apart in the ledger.** This agrees with Now-Next-Later (ProdPad), Roadmaps Relaunched and Cagan's high-integrity commitments.
- **A dated go, change or stop call, with sign-ups rejected as a measure** (B5.1, B6.3). This agrees with Ries's pivot-or-persevere, the North Star framework's warning on vanity counts and GOV.UK's view that stopping is a legitimate result.
- **Every AI claim traces to a quote that is checked in code.** This agrees with the central guardrail in the AI-research guidance and with atomic research. The fixed vocabulary of route questions and seven statement kinds matches repository guidance on tags.

## 3. Where it departs from the methods

**Looks like a mistake (the app breaks its own rule):**

| Departure | Method | Item | Note |
|---|---|---|---|
| The roadmap draft is not given the adopted direction, and "now" is whatever is already committed | Rumelt; Roadmaps Relaunched; ProdPad | `prompts.py` ROADMAP; `distill.py` | Inherited promises and the PM's chosen push land in one column, which A5.1 says to keep apart. Send the adopted direction as citable entries and mark each item "follows from the direction" or "inherited obligation". |
| The Roadmap screen is the same on both routes and is available from day one | Lean Startup; Working Backwards | Route B ignoreAtFirst; `roadmap.js` | Route B says there is nothing to schedule until the call. Show that sentence on the page until B5.1 is answered, and limit a Route B draft to the first version. |
| Some scripted asks are leading or hypothetical | The Mom Test; Torres | A5.1 "Does that sound right?", B5.2 "would you use it next week", A3.3, B2.4 | B2.2 itself warns against these. Each sits beside a stronger check, so this is a low-severity wording fix: ask for a diary date in B5.2, and add "the last time it was down, what did you do?" to A3.3. |
| A line quoted from a loaded document gets a fourth basis word, "a document", listed last in an order the code calls weakest first | Gilad's confidence meter; Bland; atomic research | `grounding.py` BASIS_ORDER against A1.4 | A1.4 says such lines are "told once". The order only affects label sequence, so the fix is vocabulary: call it "told, in [title]" or place it beside "told". |
| The AI drafts a direction that replaces "Where you stand" | AI-synthesis guidance | `prompts.py` DIRECTION against `aiNeverDoes` in routes.json | The stated rule says the AI never writes a position. The server checks that a sentence cites a real passage, not that the passage supports it. Update the rule to say what drafts do, and reword "Every sentence shows what it rests on" to say the citation shows where to check. |
| "I decide what is in or out; you decide how" | Cagan; Torres's product trio | B5.4; A5.1 | The wording understates joint solution work. In Route A the team is not shown the three candidates before the pick. Reword B5.4 and add one ask in A5.1 ("Which would you choose, and what am I missing?"). |

**Looks like a defensible choice:**

- **No figure at all for the first quarter** (A5.5 trap, both ignoreAtFirst lists) against Torres, Cagan, OKRs, SVPG and GOV.UK beta. This is defensible for the first month and for five first users. It stops being defensible once the product has more users than can be watched; the narrow remedy is in section 4, items 1 and 2.
- **No counting or ranking of needs** (B1.3, B2.4, `aiNeverDoes`) against Ulwick's Outcome-Driven Innovation. This is right at this stage, and Ulwick's method also starts qualitatively.
- **The first fix is not steered toward the sponsor** (A4.5) against Watkins. A4.5 bans choosing a fix because the sponsor mentioned it, not fixes the sponsor values. Add: of the candidates that pass, prefer one the sponsor would recognise, and tell them when it is done.
- **Changing how the team works is ignored at first** against Lenny's Newsletter on team-facing quick wins. The ban on reorganising is sound. What is missing is one move to settle a blocked decision that several team members raised (A4.2).
- **Three dated stories, or five people who could not give one, is enough** (stage B2) against Blank and Running Lean. The threshold is lower than theirs but softened by two recruiting routes. Add to B2.4: "were these the wrong people, and did anyone point to someone who has it worse?"
- **Watching named users instead of cohort accounting from the first version** against Ries. This is deliberate and reasonable within the route's horizon.

## 4. What is missing

Ranked by how many lenses raised each gap independently, then by severity. The first five are the top five.

1. **TOP — The figure the product is already judged by.** Route A never asks for an existing target, regular upward report or written objective, nor what the budget holder will look at on the known funding date.
   - Methods: Pendo, Aha and ProductPlan first-30-days guides; Atlassian; OKR practice; SVPG; GOV.UK beta. Three lenses.
   - Route: A.
   - Smallest change: one sponsor ask in A1.1 ("Is there a figure or target this product is already reported against, to whom, how often? May I see the last report?"), add "the last report that goes upward" to the A1.4 reading list, and one ask to the budget holder in A5.5 ("At [date], what will you look at to decide, and who holds it?"). Told once, read once, not kept up.

2. **TOP — Whether the watched few are typical.** Route A judges its one thing by returning to the same three people, and customer contact after week four is one of three optional weekly moves. It is like judging a restaurant by re-asking the three diners you already sat with and told about the fix.
   - Methods: Torres (weekly contact, outcome as behaviour); Nielsen Norman Group on saturation; OKRs; Perri; Amplitude's North Star; Ries. Four lenses.
   - Route: A mainly; B after the first five to ten.
   - Smallest change: in A5.5, at least every other week the move is a person who uses it, and alternately one not yet met from a group the first three did not cover. If a record already shows the behaviour across everyone (the A1.5 usage list, the complaints desk), read it once before the push and once on the look-again date. Add "which kind of user have I not watched?" to A5.1.

3. **TOP — What comes after the first decision.** Route A is detailed to week four and names nothing due at two or three months, and no route item points to the Direction and Roadmap screens. Route B ends at "carry on" without naming the next group, who switches the old way off, or whether anyone but the PM could win the next five. Neither route asks for a one-sentence longer aim, so the roadmap's "later" column has nothing feeding it.
   - Methods: 30-60-90 plans; Watkins; ADKAR; Kotter steps 7 and 8; GOV.UK beta; Ries's growth hypothesis; Blank's repeatable sale; Moore's reference base; Roadmaps Relaunched; Perri. Four lenses.
   - Route: both.
   - Smallest change: one item after A5.5 with two dates agreed at the playback (direction adopted at about day 60, roadmap at about day 90). On a B6.3 "carry on": name the next group, who trains them, who switches off the old way and when; ask the seller "could you win the next five without me?" and a first user "who else has this?"

4. **TOP — The team hears users second-hand in Route A.** The PM watches all three users alone.
   - Methods: Torres's product trio; SVPG product model; GOV.UK. Two lenses, three findings.
   - Route: A.
   - Smallest change: in A3.1, ask one engineer or the designer to the second or third visit, cleared with the person who has been deciding.

5. **TOP — Consent and privacy when interview notes go to an AI.** The scripted consent line says "They are for me", yet notes loaded to the library go to the Claude API under the account's retention, with names extracted. The remove-names warning the content describes beside every paste box is not in `library.js`. One lens raised it, but it is the only gap that could harm someone outside the product.
   - Methods: research-repository and AI-research privacy guidance.
   - Route: both.
   - Smallest change: one line beside the paste and upload boxes, and a consent line that mentions an AI tool, or an instruction to strip names before loading.

6. **Decisions and tested beliefs are not on the ledger.** The Decisions section takes only document quotes, with no date and no "How did it turn out?". The PM's own calls and Route B's beliefs with their test lines live only in free-text answers, so Today cannot say when a test falls due. The day-one picture is also editable with no history.
   - Methods: architecture decision records; decision journals; Lean Startup's validated learning. Two lenses.
   - Route: features.
   - Smallest change: set the dated flag for decisions in `ledger.js`, let the PM file their own decision from a move card, and add a Route B section "What must be true" built from the B4.1 and B4.3 answers.

7. **Per-conversation debrief and a check of interview questions are described but not built.** The content describes a Debrief screen and a question check; the working app has one notes field per seat.
   - Methods: Torres's interview snapshot; The Mom Test. Two lenses.
   - Route: features.
   - Smallest change: a Debrief box on the person page using the three prompts already written, saved as a source and read by the existing job. Build the question check or remove the description.

8. **Compliments and future promises are filed like facts.** The READ prompt has no rule that "we would definitely use that" is an opinion.
   - Methods: The Mom Test.
   - Route: features.
   - Smallest change: one sentence in READ, and in DIRECTION "do not rest a value line on an opinion alone".

9. **No pre-mortem.** One sceptic is one voice, by the app's own rule.
   - Methods: Klein.
   - Route: both.
   - Smallest change: in B5.4 and the A5.2 rehearsal: "It is six months on and this has failed. Each of you write why, alone, before anyone speaks."

10. **Nobody is asked who will argue for the direction.**
    - Methods: Kotter step 2; critiques of Mendelow.
    - Route: both.
    - Smallest change: one sponsor ask in A5.2 and B5.1: "Besides you, who with standing wants this and will say so when I am not in the room?"

11. **Pace and style with the sponsor.** The holding line says four weeks whatever the situation, and how and how often the sponsor wants to hear is asked only at week four.
    - Methods: Watkins's STARS and style conversation.
    - Route: A.
    - Smallest change: two asks in A1.1, with the answer setting the date in A1.3.

12. **The size of the go is not tied to the evidence, and the build has no time limit.** A second belief marked "would end it" can reach the build untested, and the sponsor is never asked how long a first version is worth.
    - Methods: Bland; Gilad's GIST; Shape Up's appetite and circuit breaker.
    - Route: B.
    - Smallest change: one look in B5.1 for each such belief (test it by hand first or make the go smaller), and one sponsor ask for a time limit, with a moved range becoming their decision in B6.2.

13. **Rough size and reach of the one thing.**
    - Methods: RICE, as prompts for judgement.
    - Route: A.
    - Smallest change: in A5.1, ask "as a range, how long and who?" and reread the usage list once.

14. **Buyer's story, fear of switching, and the social side of the job.** Route A hears why customers bought only from sales. Neither route asks what the person fears would go wrong for them. Route A's user and payer asks are functional only.
    - Methods: Moesta's switch interview and four forces; Christensen.
    - Route: A for the switch interview, both for the rest.
    - Smallest change: one timeline ask to a recent buyer in A3.3; one past-anchored question in B4.2 and A5.1 ("The last time you changed how you did this, what went wrong?"); one follow-up in A3.2 and B2.2 ("who noticed, and what did it mean for you?").

15. **Usability and harm are not named among what must be true.**
    - Methods: Cagan; Torres.
    - Route: B.
    - Smallest change: two more areas in B4.1, and in B4.2 "hand over the sketch, name the task, say nothing".

16. **Speaker attribution and unreviewed lines.** A speaker is accepted if the name appears anywhere in the source, and drafts use lines the PM has not reviewed without saying how many.
    - Methods: studies of AI qualitative analysis; human-review guidance.
    - Route: features.
    - Smallest change: show "attributed to" until confirmed, accept a speaker only when the name is near the quote, and add one sentence to the draft note.

17. **Smaller items, each a one-line addition:**
    - A seat for a working peer such as a marketing counterpart or fellow product manager (Watkins; Route A).
    - Which teams this team waits on and who is shared (Team Topologies; A4.1).
    - Two or three ways to deliver the one thing (Double Diamond; A5.1).
    - A needs list in users' words on the direction page (Torres's opportunity tree; both routes).
    - One sentence saying what this replaces and why it is better, read to a first user (Moore; Working Backwards; B5.3).
    - "What do we have that the alternative cannot match?" (Biddle's DHM; A3.3).
    - Sort first users by who would be stuck (Superhuman's method; B6.3).
    - Widen A4.2's "last time someone tried" beyond technical claims (Watkins on culture).
    - Show the seat beside a speaker's name on a filed line (repository guidance).
    - Reword Ask's empty result to "nothing matching the words of your question".

## 5. What it does that the methods do not

- **The takeover itself: a real strength.** Six lenses independently found no counterpart in the methods for the interim decider (A1.2), the holding line (A1.3), inherited spoken promises (A2.1), notice periods worked back to the real decision date (A2.2), the order of bad news (A2.3), the first stop (A5.3) and the written refusal (A5.4). The methods start with a pilot already cleared for take-off; Starting Line covers the handover in the cockpit.
- **The PM inside an organisation on Route B: a real strength.** Explore, prove or deliver (B1.1), a promise already made (B1.5), a sceptic setting dated stop conditions (B1.3), rule-owner queues started early (B1.4) and the debt to everyone who gave time (B5.5). The startup methods are written mainly from the founder's seat.
- **Provenance checked by machine: a real strength with one caveat.** Exact-quote checking, uncited sentences removed and counted, the basis derived from citations and disagreeing sources shown side by side go beyond Gilad's and Bland's self-graded evidence. The caveat is that the check proves the quote exists, not that it supports the sentence, and the PM still chooses guess, told or seen for their own answers.
- **The ledger of commitments that stays on Today until the PM says how each turned out: a real strength.** Research repositories store insights; none tracks what was promised.
- **The AI questions the PM's answer instead of answering: a sound principle, untested.** Nothing in the guidance covers it either way.
- **Sentences instead of measures: an untested bet.** The methods agree with the reasoning for the first weeks. Whether a PM can hold a product for a quarter and beyond on watched people alone is the claim the methods most doubt, and no desk comparison can settle it.

## 6. Method by method

| Method family | Fit | Reason |
|---|---|---|
| Watkins, The First 90 Days and STARS | Partial | Expectations, learning and early wins match; pace, style, peers and days 30 to 90 are thin. |
| New-PM onboarding guides (30-60-90) | Partial | First-month advice is all present; existing targets and the later two months are missing. |
| Torres, continuous discovery | Partial | Interviewing and assumption tests are strong; the trio, weekly contact floor and a standing list of needs are weak in Route A. |
| Cagan and the SVPG product model | Partial | Risks, viability and problems-not-features match; joint solution work and a measured outcome do not. |
| The Mom Test | Strong | Built in almost word for word; a few of the app's own asks break the rule. |
| Jobs-to-be-done (Christensen, Moesta) | Partial | Job framing and workaround-as-rival match; switch interview, anxiety and the social side are missing. |
| Ulwick, Outcome-Driven Innovation | Weak | Scoring needs across a large sample is ruled out by design, defensibly at this stage. |
| Blank, customer development | Strong | Route B is built on direct contact and proof by commitment; the stopping threshold is lower. |
| Lean Startup and Lean Canvas | Partial | Riskiest-assumption testing and pivot call match; growth hypothesis, cohort counting and a belief log are absent. |
| Moore, Crossing the Chasm | Partial | Beachhead and whole product match; reference base and positioning sentence are missing. |
| Working Backwards (PR/FAQ) | Partial | The offer is tested with users, but no single customer-facing sentence is written. |
| Sean Ellis and Superhuman fit survey | Weak | Asked as an open question in Route A only; the survey form is rightly unsuitable at this scale. |
| Rumelt, strategy kernel | Strong | A5.1 and the drafted direction have the kernel's shape; the roadmap draft is not tied to it. |
| Now-Next-Later and Roadmaps Relaunched | Partial | The format matches; the roadmap does not hang from the direction and no vision feeds "later". |
| OKRs and North Star | Weak | Agrees on what counts as value and on focus; declines a quantified measure and never asks for inherited targets. |
| RICE | Partial | Confidence is handled in words; reach and effort are absent in Route A. |
| Perri, Product Kata and the build trap | Strong | Route B follows the kata; the long-term direction step is missing. |
| Biddle, DHM | Partial | "Why us" is asked in Route B only. |
| RACI and DACI | Strong | Decision rights are asked more concretely than the frameworks require. |
| Mendelow's power and interest grid | Strong | The same triage through named seats; supporters are not named. |
| Kotter and ADKAR | Partial | Short-term win present; guiding coalition and spread beyond the first group are missing. |
| GOV.UK Service Manual and US Digital Services playbook | Strong | Discovery and alpha are followed closely in Route B; beta's transition and performance data are not. |
| Team Topologies | Partial | Adoption over mandate and thinnest version match; upstream waits are not asked in Route A. |
| Bland and Strategyzer (assumption mapping, Test Card) | Strong | B4.1 and B4.3 are these tools in sentences; one test per belief is fewer than Bland asks. |
| Gilad, confidence meter and GIST | Partial | Say-versus-do ranking matches; the size of the go is not tied to evidence. |
| Klein, pre-mortem | Weak | A sceptic and open push-back exist; no independent written failure reasons. |
| Shape Up | Partial | No-gos and scope cutting match; no appetite and no circuit breaker. |
| Decision records and journals | Partial | Answer history and adopted versions fix beliefs in time; the ledger does not hold the PM's decisions. |
| Double Diamond and value proposition canvas | Strong | Problem before solution in Route B; Route A does not diverge on how. |
| Atomic research and research repositories | Strong | Fact kept apart from reading, fixed vocabulary, more than one voice; the document basis word is inconsistent. |
| AI-assisted research guidance | Partial | Quote verification is stronger than the guidance asks; consent, attribution and unreviewed lines fall short. |

## 7. Limits of this test

- **This is a desk comparison of written content and code against written methods.** It shows whether the concepts are consistent with accepted practice, not whether they work.
- **Sources: 104 were consulted across the eight lenses, and none was recorded as fetched and read in full online.** Most method claims rest on search-result summaries of the named sources; a number rest on the researchers' memory of the books (notably Shape Up, Blank's repeatable sale, the Running Lean interview count, Christensen's 2016 article, decision journals and parts of Cagan's Inspired). Quotations of methods should be treated as paraphrase until checked against the originals.
- **Findings marked "partly" were narrowed by a sceptic's check** and are reported here in their corrected form. Several original claims overstated the gap.
- **My own check of the product was partial.** I confirmed the 46 items across both routes, the word-absence searches (no "target", "metric", "objective", "culture", "harm", "appetite" in `routes.json`), and four code claims: the basis order in `grounding.py`, the roadmap "now" rule in `prompts.py`, draft material including unreviewed lines in `distill.py`, and the speaker check in `store/statements.py`. I did not re-read every item's full text myself; the item quotations come from the researchers.
- **Only a real PM using it would show:**
  - whether the pace is achievable, with roughly 23 questions and 18 seats in four weeks alongside the day job;
  - whether sponsors accept sentences where they expect figures;
  - whether the PM keeps filing and reviewing lines after week two;
  - whether a drafted direction is edited or adopted as written;
  - whether watching three people ever misleads on a product with hundreds of users;
  - how the prompts behave with a live model on messy documents.

Files: `app/content/routes.json`, `app/ai/prompts.py`, `app/ai/distill.py`, `app/grounding.py`, `app/store/statements.py`, `app/static/js/views/ledger.js`, `app/static/js/views/library.js`, `app/static/js/views/roadmap.js`.
