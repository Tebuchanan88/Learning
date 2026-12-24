# Internals: what the interface builds on

Run: `uv run uvicorn --factory app.main:create_app` (add `--reload` when developing). Tests: `uv run pytest`. With no `APP_PASSWORD`, set `STARTING_LINE_LOCAL_ONLY=1` to use it on this machine.

## Layout

| Path | What it holds |
|---|---|
| `main.py` | `create_app(config=None)`: migrations, startup recovery, middleware, routers, static files |
| `config.py` | `Config` (from env), `DEFAULT_MODEL`, upload caps |
| `db.py` | `MIGRATIONS` (append a string to add one), `session(path, write=True)`, `connect`, `rows`, `one`, `DATA_TABLES` |
| `deps.py` | `get_conn` (one connection and transaction per request), `get_config` |
| `errors.py` | `ApiError(status, code, message)`, `not_found`, `invalid`; every error leaves as `{error:{code,message}}` |
| `security.py` | cookie session and server-side sign-out, loopback-only mode, mutation checks, security headers, login throttle, the watch for a proxy the server was not told to believe |
| `content.py` | `routes.json` accessors: `route`, `items`, `ordered_items`, `item`, `item_ids`, `question`, `conversation`, `question_list` |
| `grounding.py` | the grounding rules as code (below) |
| `parsing.py` | `parse_file(filename, bytes) -> Parsed`, `ParseError`, `clean`, `strip_html` |
| `clock.py` | `now()` (UTC text, sortable), `today()`, `plain_date()`; tests move it with `clock.advance()` |
| `store/` | all SQL. Routes and jobs call these functions, never raw SQL |
| `services/` | `today.build`, `brief.build` / `brief.markdown`, `changes.material_since` |
| `routes/` | `session`, `workspace` (content, workspace, answers, seats, settings, export, delete), `sources` (sources, statements, mentions, conflicts), `today` (today, brief) |
| `routes/ai.py` | `POST /sources/{id}/read`, `/ai/*`, `GET /chats` |
| `routes/distill.py` | `POST /distill/direction`, `/distill/roadmap`, `/distillations*` |
| `ai/` | the Claude layer: `llm.py`, `fake.py`, `schemas.py`, `prompts.py`, `validate.py`, `reading.py`, `jobs.py`, `distill.py`, `shape.py` (see "The Claude layer" below) |

## Connections and transactions

- Every store function takes a `sqlite3.Connection` first. In a route use `conn = Depends(get_conn)`; it commits when the route returns and rolls back if it raises.
- A background job opens its own: `with db.session(config.db_path) as conn:`. That block holds SQLite's write lock (`BEGIN IMMEDIATE`). **Never hold it across a Claude call**: every write request would wait behind it (30 second timeout). Call Claude with no session open, then open a short session to file the result of one chunk.
- `db.session(path, write=False)` for read-only work.
- Timestamps are `clock.now()` text. Dates the PM sets are `YYYY-MM-DD`.

## Grounding (`grounding.py`)

- References are strings: `"s<statement id>"` (`statement_ref(12) -> "s12"`), `"a:<item id>"` (`answer_ref("A1.1") -> "a:A1.1"`) and, for a roadmap only, `"d<distillation id>.<n>"` (`direction_ref(3, 2) -> "d3.2"`): the n-th sentence of an adopted direction. `parse_ref` reads them back; `direction_sentence(conn, (id, n))` resolves the last kind.
- `SourceText(text).locate(quote, within=(start, end))` returns `(start, end)` in the original text or `None`. Whitespace is normalised on both sides; nothing else is. Quotes under 10 characters do not count. `locate_quote(text, quote, within)` is the one-off form. Use it for job 3 too (the quoted span must be in the PM's answer).
- `SourceText.has_name(name)` (whole words) and `.has_phrase(text)`.
- `split_chunks(text)`: about 12,000 characters, cut at paragraph boundaries, about 400 characters of overlap.
- `keep_cited(lines, allowed_refs) -> (kept, removed_count)`: drops any `{text, refs}` line with no reference from `allowed_refs` and strips unknown references from the rest. Pass the set of references that were in the supplied context. Store `removed_count`.
- `rests_on(conn, refs) -> ["guess" | "told" | "seen" | "document" | "direction", ...]`: computed from the references, weakest first. The model never chooses this.

## Store functions the Claude layer calls

The Claude layer is built on these. The interface does not call them; it uses the routes under "The Claude layer".

**Reading a source (job 1)** in `store/sources.py` and `store/statements.py`:

1. `sources.start_read(conn, source_id, fresh)` returns the chunks to read (`id, idx, start, end, text`), or `None` if the source is missing or already being read. `fresh=True` is a re-read: statements still `new` and all names found are removed, `kept` and `dismissed` statements survive, every chunk is read again. `fresh=False` carries on after a failure: only unread chunks come back. Chunks already exist (made when the source was added).
2. Per chunk, after the Claude call: `statements.file(conn, source_id, candidates, within=(chunk.start, chunk.end), route_id=...)` and `statements.file_mentions(conn, source_id, names)`. Both verify against the source text and return what was added and how many were dropped. `file` also returns `duplicates` (overlap between chunks, or a re-read of a kept quote) and `item_ids` (route items that gained a statement: run job 2 on these). A speaker or `when_text` not written in the source is blanked. `due_on` is never set here.
3. `sources.chunk_done(conn, chunk_id, dropped=...)` with the dropped count of statements plus names for that chunk.
4. On a failed chunk: `sources.fail_read(conn, source_id, error_sentence, chunk_id=...)`. What was filed from earlier chunks stays. Stop there.
5. After the last chunk: `sources.finish_read(conn, source_id)`.

`sources.read_extent(source)` gives "2 of 5 parts were read; the rest was not." for the interface. At startup `sources.recover_interrupted` marks any source left `reading` as failed, and `sources.note_unchecked` writes into its `check_note` the questions that gained lines from it and still wait for the check for disagreements (`source_checks`). The same function is used when a reading stops early or its thread dies.

`DELETE /sources/{id}` and `DELETE /workspace` answer 409 while a source is `reading`.

**Conflicts (job 2)**: `statements.find(conn, item_id=..., statuses=("new", "kept"))`, `answers.get(conn, item_id)`, then `conflicts.add(conn, item_id, a_statement_id, b_statement_id=...)` or `conflicts.add(conn, item_id, a_statement_id, b_answer_item_id=item_id)`. It returns `None` for an id that does not exist, the same statement twice, or a pair already recorded (so a settled conflict is not reopened by a re-run).

**Questions and requests (jobs 3, 4)**: `answers.get`, `seats.get`, `seats.put(conn, conv_id, request=...)`, `workspace.get`, `content.conversation`, `content.item`.

**Ask (job 5)**: `search.search(conn, question, kinds=..., limit=...)` returns `{hits: [{kind, ref, source_id, body, score}], matched, left_out, query}` ranked by bm25. `kind` is `statement` (ref = statement id), `chunk` (ref = `source_chunks.id`) or `answer` (ref = item id). Dismissed statements and empty answers never come back. Put `left_out` in `context_note`. A chunk hit is raw source text, not a citable reference: cite statements and answers, or decide how chunk excerpts are cited and verified before using them. Save with `chats.add(conn, question, answer, removed_count=..., context_note=...)`; list with `chats.all`.

**Distilling (jobs 6, 7)**: `answers.all`, `statements.find(conn, statuses=("new", "kept"))`, `statements.find(conn, kinds=("commitment",))`, `conflicts.find(conn, status="open")`. Save with `distillations.create(conn, kind, content, model=..., removed_count=..., context_note=...)` (version numbers are per kind). `distillations.update_content` edits a draft and raises `ValueError` for an adopted version. `distillations.adopt(conn, id)`; for a direction also call `workspace.set_position(conn, text)`. `distillations.latest_adopted(conn, kind)` and `services.changes.material_since(conn, adopted_at)` give "what is new since the adopted version".

**Model and events**: `settings.model(conn, config) -> (name, "setting" | "env" | "default")`. `events.log(conn, kind, sentence, ref)` for anything the home screen should mention; kinds are listed in `events.KINDS` (add to the set if you need another). The store functions above already log their own events.

## Things the interface needs to know

- Send `X-Requested-With: starting-line` on every POST, PUT, PATCH and DELETE, with a JSON or multipart body (an empty body is accepted).
- With no `APP_PASSWORD` the app answers nobody, unless `STARTING_LINE_LOCAL_ONLY=1` (`Config.local_only`): then only direct requests from this machine addressed to `localhost`, `127.0.0.1` or `[::1]`, with no `Via` or forwarding header. A request that carries one (`security.FORWARDING_HEADERS`) is answered 403 `local_only_proxy` with a sentence saying it came through a proxy and that a proxy needs `APP_PASSWORD`; `/api/me` gives the same sentence as `reason`.
- `GET /api/me` works signed out: `{signed_in, password_required, reason?}`.
- CSP: scripts from `'self'` only (no inline script, no inline event handlers). Inline `style` attributes are allowed. Fonts from Google Fonts are allowed.
- Call `POST /api/workspace/seen` once when the app opens. After 30 minutes away, "since you were last here" starts from the end of the last sitting.
- Links in `/api/today` and in events are hashes: `#today`, `#move/<item id>`, `#library`, `#library/<source id>`, `#ledger`, `#direction`, `#roadmap`.
- `PUT /api/answers/{item_id}`, `/seats/{conv_id}`, `/workspace` take any subset of fields. `PATCH /api/statements/{id}`: `due_on: ""` clears the date.
- `POST /api/sources/upload`: multipart field `files` (repeated), optional `kind`. Answers `{added: [source], failed: [{filename, message}]}`; show both.
- A source's `note` says what parsing could not read (PDF pages with no text, email attachments). Show it.
- `DELETE /api/workspace` takes `{product: "<the product sentence, exactly>"}`; with no product sentence set, the phrase is `delete everything`.

## The Claude layer (`app/ai/`)

**One wrapper.** A job builds a `Call(job, system, prefix, user, schema, payload, effort, max_tokens)` and passes it to an `LLM`:

- `ClaudeLLM` (`llm.py`) uses the anthropic SDK: `client.beta.messages.stream(...)` then `get_final_message()`, adaptive thinking, `output_config.effort` set on every call (medium; low for a request; high for a direction or roadmap), the schema as `output_format` (sent as `output_config.format`), `fallbacks="default"` with the `server-side-fallback-2026-07-01` beta, and `cache_control` on the last system block (instructions, then the route's question list from `prompts.route_prefix`).
- `stop_reason` `refusal` and `max_tokens` are errors. `schema_enforcement_failed`, or a reply the SDK cannot parse, is sent once more and then is an error. Each SDK exception becomes an `LLMError(status, code, sentence)`, which is an `ApiError`, so it leaves as `{error:{code,message}}`.
- `FakeLLM` (`fake.py`) is used when `Config.fake_llm` is set. It builds schema-valid output from `Call.payload` by fixed rules. It says nothing about how Claude behaves.
- `get_llm(config)` raises `LLMError(503, "no_credentials", ...)` when there is no key, token or `ant auth login` profile and the fake is off. Every Claude route checks this before it changes anything.
- Tests script the model with `client.app.state.llm = Scripted(read=..., ask=...)` (`tests/test_ai_flows.py`).

**Prompts** (`prompts.py`). Each job's instructions give the goal, who it is for and the rules. Material goes inside `prompts.fenced(text)`: a tag whose name is derived from the text and does not occur in it, so the material cannot close its own fence. The instructions say the fenced text is data and is not to be obeyed.

**Checks on what comes back** (`validate.py`, pure functions, plus `grounding.py` and `statements.file`):

| Job | What is dropped, and counted |
|---|---|
| 1 read | a quote not in the text, an unknown kind, a name not in the text, and in a debrief a quote that takes in a prompt line or the PM's own reading (counted in `sources.dropped_count`); an off-route item id, a `when_text` not written in the source, or a speaker not written near the quote (taken off; the line is kept) |
| 2 conflicts | a pair with an id that was not supplied, or the same id twice. The model returns ids only |
| 3 questions | a question whose quoted phrase is not in the PM's answer; any past three |
| 4 request | a sentence with a number that was not supplied; any past three |
| 5 ask | a line with no supplied reference and no verified quote; a line with a number that is not in what it cites |
| 6 direction | a line with no supplied reference; a line with a number not in what it cites; a gap for an item not on the route |
| 7 roadmap | a reason with no supplied reference; an item left with no reason or no title; an item whose title or outcome has a number not in what it cites. "For whom" is left empty when its words are not in what the item cites (said in `context_note`). On route B before the call, every item placed under Later (counted in its own sentence in `context_note`, not in `removed_count`) |
| 8 question check | a comment whose quoted words are not, character for character, inside one of the PM's questions, or run across two; a quote of part of a question that is under 10 characters or occurs in more than one question (it is never attached to the first place the words occur); an unknown problem; the same problem twice on one question (`dropped`). A rewording that does not end in a question mark, or has a name or number not in the PM's questions, is left off and the comment kept (`rewordings_left_off`) |

**Near, for a speaker.** `SourceText.name_near(name, span, window=SPEAKER_WINDOW)`: the name, as a whole word and as written, is in the same paragraph as the quote (out to the nearest blank line on each side, which is also one turn of a transcript laid out in paragraphs), or within `SPEAKER_WINDOW` (200) characters before or after it. A name inside the quote itself counts only when the quote opens with it or it is followed there by a colon or a word of saying ("Anna Lee said"), and a name on a line that lists who was there (`Attendees:`, `Present:`, `To:` and the like) counts only for a quote on that same line. Otherwise `statements.file` stores no speaker. A stored speaker is an attribution: `speaker_confirmed` is false until the PM presses "Yes, they said it" (`PATCH /api/statements/{id}` `{speaker_confirmed: true}`); `{speaker: ""}` takes the name off, and reading again does not put it back on a line that survives. A name cannot be typed in. Speakers stored before this rule were not checked again; they show as attributed. `speaker_seats` lists the seats of the PM's route whose name matches the speaker (case and spacing aside), and the pages show the seat in brackets. In a document with no blank lines the whole text is one paragraph, so any name in it counts as near; that is one reason a speaker is only an attribution until confirmed.

**Opinions.** The READ prompt says a compliment, an intention or a promise in passing is `opinion` unless the speaker bound themselves to a dated action; the server cannot check that. What it does check: `shape.line` sets `opinion_only` and `note` ("Rests on an opinion only.") on any drafted or answered sentence all of whose live citations are statements of kind opinion. The sentence is kept. Neither key is stored.

**Unreviewed lines.** `shape.review_note(conn, lines, what)` gives `{cited, unreviewed, sentence}` for a chat (`review`), a direction and a roadmap (`review` on the distillation): how many distinct statements it cites and how many of those the PM has neither kept nor dismissed. It is worked out on each read. It is a sentence beside the draft and appears nowhere else.

`rests_on` and `cited` are added when a line is read out (`shape.py`), from its references. They are never stored and never come from the model or the browser.

**Reading in the background** (`reading.py`). `POST /sources/{id}/read` marks the source `reading`, commits, then starts a daemon thread (a Claude call blocks, so this is a thread and not an asyncio task). At most two sources are read at once. Each part is one model call with no session open, then one short session to file it. A failed part calls `sources.fail_read` and stops. After the last part, job 2 runs for every question that gained a statement; if that check fails the source stays `read` and `sources.check_note` says which questions were not checked (also logged as a `conflict_check_failed` event). `reading.wait()` blocks until reads in progress finish (tests, scripts).

## Claude routes, for the interface

All `POST`; all can answer 503 `no_credentials`, or 502/503 with a `claude_*` code and a sentence to show as it is.

- `GET /api/ai/status` and `claude` in `GET /api/settings`: `{available, kind: claude|fake|none, message}`.
- `POST /api/sources/{id}/read` with optional `{"fresh": true}`. 202 with the source. Default: a source already read is read again from the start (unreviewed statements replaced, kept and dismissed survive); a failed one carries on with the parts not yet read. 409 `reading` if it is already being read. Poll `GET /api/sources/{id}`: `status`, `chunks_done` of `chunks_total`, `read_extent`, `error`, `dropped_count`, `check_note`.
- `POST /api/ai/find-conflicts/{item_id}`: `{added, dropped, checked, left_out}`. Runs by itself after a read; this is for "check again" on a move card. At most 80 passages on one question are compared (`left_out` says how many were not).
- `POST /api/ai/question-answer/{item_id}`: `{questions: [{question, quoted, start, end}], dropped, answer_text}`. Offsets are into `answer_text`. 422 when there is no answer yet. Not stored.
- `POST /api/ai/draft-request/{conv_id}`: `{draft, removed, saved}`. `saved` is true only when the seat had no request; the PM's own text is never written over.
- `POST /api/ai/ask` `{question}`: 201 with the chat `{id, question, answer: [line], covered, removed_count, context_note, created_at}`. `GET /api/chats` lists them, newest first.
  - A line is `{text, refs, quotes, rests_on, cited}`. `refs` are `s<id>` and `a:<item>`. `quotes` are passages verified in a part of a document that may not have been read yet: `{source_id, source_title, quote, start, end}` with offsets into the source text. `cited` resolves each ref to `{type: statement|answer|removed, ..., link}`.
  - `covered: false` with an empty answer is one of two things, told apart by `matched` (stored in `chats.matched`): false when nothing matched the words of the question and Claude was not asked (the page says so and suggests other words), true when passages matched and none answered it. `context_note` says what was searched, what was left out and which sources have not been read. `review` is described under "Unreviewed lines".
- `POST /api/ai/check-questions/{conv_id}`: reads `seats.questions` (saved with `PUT /api/seats/{conv_id}` `{questions}`), one question to a line. `{conv_id, questions_text, questions: [{text, start, end, comments: [{problem, quoted, start, end, reworded}]}], dropped, rewordings_left_off}`; `problem` is `leading`, `hypothetical`, `future` or `opinion`; offsets are into `questions_text`. 422 when there are none. Nothing is stored and the PM's questions are never changed.
- `POST /api/seats/{conv_id}/debrief` `{said, surprised, asked_for, occurred_on}` (`store/debriefs.PROMPTS`, the three of the route content's Debrief screen): 201 `{source, reading, message, seat, kept_as_note}`. `said` and `asked_for` become a source of kind meeting titled `Debrief: <name (seat)>` with `sources.seat_id` set, no author (the PM wrote it; the seat says who it was with) and the day in `occurred_on`, each non-empty part under its prompt; then the ordinary read starts. `surprised` is the PM's reading and never enters the source: it is appended to `seats.notes` as `What surprised me, <day>: ...` (`kept_as_note`, and `seat` is the seat as stored). With only `surprised`, `source` is null. With no credentials, or when the read cannot start, the notes are still saved, `reading` is false and `message` says so. 422 when all three are empty.
  - `debriefs.not_theirs(text)` gives the spans of a debrief no line may come from: each prompt line, and everything under "What surprised you?" in a debrief saved before the reading was kept out. `statements.file` drops and counts a candidate that touches one (for any source with a `seat_id`), `jobs.ask` passes them as `off_limits` so an answer cannot quote them from an unread part, and `reading.read_call` tells the model who wrote the notes and not to quote a heading. A line already filed from such a section in an older debrief stays until the PM dismisses it or reads the debrief again.
  - `parts.titleDate` joins a title and its day, and leaves the day off when the title already ends with it (debrief titles from before).
- `POST /api/distill/direction`, `POST /api/distill/roadmap`: 201 with a draft. 422 when there is nothing to draft from.
- `GET /api/distillations?kind=`, `GET /api/distillations/{id}`, `PUT /api/distillations/{id}` `{content}`, `POST /api/distillations/{id}/adopt`.
  - Direction content: `{sections: {value, in_the_way, will_do, will_not_do, change_my_mind: [{text, refs, origin, rests_on, cited}]}, gaps: [{text, item_id, question, link}], needs: [{text}], drafted_count}`. `section_names` gives the headings. `needs` is the PM's own list of what people need, in their words (`#needs` on the page): no model is asked for it or sent it, it is not numbered for citing and not part of `position_text`, an edit that leaves the key out keeps it, and a new draft starts with the newest version's list.
  - Roadmap content: `{horizons: {now, next, later: [{id, title, for_whom, outcome, why: [{text, refs, rests_on, cited}], open_questions: [{item_id, question, link}], origin, rests_on, kind, kind_worked, kind_mine}]}, from_direction}`. See "The roadmap and the direction" below.
  - To edit, send the same shape back (extra keys such as `rests_on` and `cited` are ignored; `open_questions` may be ids or the objects). A line whose words changed, or a new line, comes back with `origin: "mine"`. References that do not exist are taken off. A roadmap item with an unknown or missing `id` is new: it gets an `m<n>` id and `origin: "mine"`. Moving an item between horizons or reordering is just sending it in its new place. 409 `adopted` for an adopted version.
  - Adopt: 422 if empty. Adopting a direction writes `workspace.position` as plain text (heading, then that section's lines).
  - `since_adopted`: null when no version of that kind is adopted, else `{adopted_id, adopted_version, adopted_at, sources, statements, answers, any}` from `changes.material_since`.
  - `removed_count`, `context_note` and `review.sentence` are to be shown with the draft. `untouched` is true while no word of Claude's draft has been changed and nothing drafted has been taken out (direction: every line still `drafted`; roadmap: no drafted item's title, outcome or "for whom" differs from `drafted_as`, no reason reworded or added, no item of the PM's own; and the drafted lines, items and reasons still number `content.drafted_count`, stored when the draft was made; a draft from before has none and is judged on words alone); moving an item is not a change. Adopting stores it as `adopted_as_drafted`, and both pages say so beside Adopt and on the adopted version.

## The ledger of the PM's own, and histories

- `decisions` (store `decisions.py`, routes `routes/ledger.py`): `GET /api/decisions?item_id=`, `POST /api/decisions` `{text, decided_on, look_again_on, item_id}`, `PATCH /api/decisions/{id}` `{look_again_on, outcome, outcome_note}` (like `POST`, 422 for a look-again day before the day decided), `DELETE`. The words and the day are a record and are not edited; a wrong one is removed and filed again. Today's `decision_look_again` shows one from its look-again day until it has an outcome. A decision is not a source: Ask and the drafts do not read or cite it.
- `belief_tests`: `decisions.BELIEF_ITEMS = {"B": ("B4.1", "B4.3")}`. `GET /api/beliefs` splits the PM's answer to each into entries with `split_beliefs` (one per line; a run of "1. 2. 3." on one line is split; a lead-in ending in a colon is dropped, and so is a verdict after the last numbered belief that points at the list's own numbers, "Weakest: 1. ...") and joins any date and outcome stored for that exact text. `PUT /api/beliefs` `{item_id, text, due_on, outcome, outcome_note}` is 422 unless `text` is an entry `GET /api/beliefs` lists. An entry whose words have since left the answer stays listed with `in_answer: false`; `POST /api/beliefs/move` `{item_id, from_text, to_text}` moves its date and outcome to a line now in the answer (422 if that line has a date or outcome of its own), and Today's sentence says the line has left the answer. Today's `belief_due` is said from seven days before the date (`DUE_SOON_DAYS`) until there is an outcome. Route A answers `{available: false}`.
- A dated statement of kind decision is on Today like a dated commitment (`decision_due`).
- `workspace.update` keeps the replaced text of `position` (in `position_history`, `replaced_by` empty) and of `day_one` (in `day_one_history`, `GET /api/workspace/day-one-history`). The page saves as the PM types, so a run of edits each within `COLLAPSE_MINUTES` (10) of the one before is one entry, however long the run (`typed_at` on the entry; `answer_history.changed_at` for answers, which follow the same rule), and typing back to that entry's text removes it. Adopting a direction still writes its own entry.

Migration 6 adds `typed_at` to the two histories and takes the seat holder's name off `sources.author` for debriefs (`tests/test_second_review.py`). Migration 5 adds `signed_out` (see Sign-in below). Migration 4 adds the three tables, `sources.seat_id`, `seats.questions`, `statements.speaker_confirmed` and `chats.matched` (set to 0 for stored chats whose note said nothing matched). `tests/test_methodology_features.py` covers all of this, including a version 3 database migrating.

## The interface (`app/static/`)

No build step. `index.html` loads `css/app.css`, `js/theme.js` (sets a chosen light or dark theme before paint) and the module `js/app.js`.

| File | What it holds |
|---|---|
| `js/app.js` | boot, sign-in, hash routing, the nav, `refresh()` (rebuilds the page from the record unless a text field has focus; then it waits for blur) |
| `js/api.js` | the one fetch wrapper: sends `X-Requested-With`, turns `{error:{code,message}}` into an `ApiError` whose message is shown as it is |
| `js/save.js` | debounced autosave (800 ms), one write at a time per key, the "Saving… / Saved / Not saved: …" line |
| `js/state.js` | content, workspace, answers and seats held in memory; `saveAnswer`, `saveSeat`, `saveWorkspace` |
| `js/dom.js` | `h()` (elements from text nodes only, never HTML strings), `fill()`, `field()`, `act()` (button busy state and error line) |
| `js/parts.js` | `quoteCard` (keep, dismiss, bring back), `refsRow` (what a line rests on; select a chip to see the passage and its source), `provenance` (removed count and context note) |
| `js/views/*.js` | one file per view; each exports a function that takes `ctx` (`arg`, `refresh`, `go`, `alive`, `onCleanup`) and returns nodes |

Hashes: `#setup`, `#today`, `#route`, `#move/<item>`, `#library`, `#library/<source>` (`/s<statement>` or `/at<offset>` scrolls to a line), `#people`, `#person/<conv>`, `#ledger`, `#direction[/<id>]`, `#roadmap[/<id>]`, `#ask`, `#brief`, `#told`, `#settings`.

End-to-end smoke: `node tests/e2e/smoke.mjs` (starts its own server with the stand-in for Claude on a free port and a temporary `DATA_DIR`; screenshots go to `tests/e2e/shots/`).

Route content: `tests/test_route_content.py` checks `routes.json` itself. Every ask goes to a seat on its route that lists the item, ids and references resolve, asks that existed before keep their positions (a seat's tick is item id plus move position, so new moves are appended, never inserted), and `form.screens` names the tabs in `app.js` and nothing the app lacks.

## Changes made during verification

- The session cookie is signed with `security.signing_key(config)` (the secret and the password together), so changing `APP_PASSWORD` signs out old sessions. Tests that forge a cookie use that key.
- An unhandled error is answered inside the security middleware, so a 500 carries the security headers and the one error shape.
- `jobs.find_conflicts(..., new_source_id=)`: when a question has more passages than `MAX_CONFLICT_STATEMENTS`, the source just read goes first, then kept lines, then the rest. `sources.set_check_note(..., failed=)` words the event as "did not cover everything" when the check ran but was capped.
- Today lists a due date on a request as well as on a commitment (`kind` is `commitment_due` or `request_due`).
- `tests/test_verification_fixes.py` pins the two behaviours above; `tests/test_auth.py` pins the cookie and the 500.

## Changes made after the four reviews

Pinned by `tests/test_review_fixes.py` unless said otherwise.

**Reading**
- Reading a source again keeps its lines (ids, `created_at`, due dates, filing, disagreements, citations). `sources.read_gen` counts reads; `statements.file` stamps `seen_gen` on a line it finds again; when the whole source has been read `statements.prune_unseen` removes only lines not found again that nothing rests on. A line the PM re-filed (`filed_by_pm`), kept or dismissed is never re-filed by a read.
- Questions that gained a line are written to `source_checks` with the part. The check for disagreements reads that table, so it also covers parts read before a failure or a restart; a failed check leaves its row.
- A part Claude declines, cuts off or cannot shape (`reading.SKIP_PART`) is marked failed and the rest is read; "Try again" sends only that part. Other errors stop the read as before.
- `reading.reserve/release/stop/stopping/busy/reap`: readers are tracked per database. `POST /sources/{id}/stop` stops before the next part. `reap` marks a source `reading` with no live reader as failed; the routes that look at reading state call it. Database sessions in the reader retry on `OperationalError`.
- `POST /sources/{id}/read` answers 409 `confirm_long` for more than `LONG_SOURCE_PARTS` (20) parts unless `{"confirm_long": true}`.
- The title, author and date of a source go to Claude inside a fence of their own.
- `LLM.run_served` returns `(output, Served(model, fallback, stand_in))`. The served model is stored on a draft; a fallback is said in `context_note` (drafts, ask) or `sources.read_note` (reads).
- Under the stand-in, `FakeLLM.run_served` returns `Served("the stand-in", stand_in=True)` whatever model is configured, so a draft reads "drafted with the stand-in" and no record carries a Claude model's name. `Served.note` is then `STAND_IN_NOTE`: it goes into `context_note` (drafts, ask), once into `read_note`, and comes back as `served_note` from question-answer, draft-request and check-questions. Settings says the stand-in does the work. Sentences about work done name who did it: `llm.maker(llm or served)` on the server and `parts.maker(note)` on the pages give "Claude" or "the stand-in", read from what was recorded with the work, so no sentence says Claude returned, wrote, marked or drafted what the stand-in made.
- `ClaudeLLM` sends the schema as `output_config.format` and parses the last text block itself after reading `stop_reason`.

**Limits**
- `MAX_TEXT_CHARS` (4,000,000) per source, pasted or uploaded; a `.docx` whose zip declares more than 60 MB unpacked is not opened.
- `security.BodyLimit` (outermost middleware) counts body bytes as they arrive: 16 KB for login, 2 MB for JSON, about 16 MB for a paste, 200 MB for an upload.
- The upload route receives and parses with no transaction open.
- The search index is addressed by rowid (statement id * 4 + 1, chunk id * 4 + 2, answers rowid * 4 + 3).
- `db.delete_result` runs `db.scrub` (FTS optimize, VACUUM, WAL truncate) after `DELETE /sources/{id}` and `DELETE /workspace`; both answer `{deleted, scrubbed}`, with a `note` sentence when the file could not be rebuilt (deleted text may still be in it), which the interface shows. `secure_delete` is on. The search index's own secure-delete option needs SQLite 3.42: `db.index_overwrites` reads whether it is on from the index itself; when it is not, `migrate` logs a warning, Settings shows `storage_note`, and a delete that could not rebuild the file says the index may still hold the words. Ids are not reused after a wipe.

**Disagreements**
- A disagreement with an answer stores `answer_text`, the words judged: `jobs.find_conflicts` passes the answer exactly as it was read before the model was called, so an answer changed while the model worked is not the one recorded (the card says it has changed since). Changing the answer's words settles its open disagreements with a note; the same line can be raised against the new words. The API gives `b.judged_text` and `b.changed_since`.
- `conflicts.find` leaves out open disagreements with a dismissed line. Settling a pair of lines settles it on every question.

**Today, ledger, brief**
- `next_move.lines_sentence`; attention kinds `unanswered_lines` (at most 4, then `unanswered_lines_more`); `GET /statements/unreviewed` for the route's marks. `today._rank` orders the attention list: a dated kind whose day has come or passed, then `source_failed` and `conflict`, then dated kinds still to come, then the rest.
- `statements.outcome` (`done`, `not_done`, `dropped`) and `outcome_note` via `PATCH /statements/{id}`; a dated line with an outcome is off Today.
- "Since you were last here" lists only `events.NEWS`; the interface posts `/workspace/seen` on open, every five minutes in view, and on leaving.
- `position_history` and `GET /workspace/position-history`; a direction draft carries `replaces_position`.
- The brief gives an unchanged adopted direction line by line with what each rests on (`brief.RESTS`: noun phrases after "rests on").
- `PATCH /sources/{id}` `{occurred_on}`; statements and citations carry `source_added_at` for sources with no date.
- `validate.grounded`: a drafted line may hold no number (figures or words) and no capitalised word that is not in what it cites. The first word of a sentence is not judged.

**Sign-in**
- `Throttle`: every password is checked, and the right one signs in at once, always. After five wrong passwords from an address the answer to each further wrong one is held back 2, 4, 8 ... 60 seconds (`POST /login` is async and sleeps; tests replace `throttle.sleep`). Answers held for one address are let go in turn: `Throttle.hold(client, wait)` returns this answer's wait plus what is left of those held before it for the same address, at most `MAX_QUEUE_SECONDS` (600), so wrong guesses sent side by side take as long as the same number in turn. At most 500 answers are held at once and 250 for one address (`MAX_HELD`, `MAX_HELD_EACH`); a wrong guess over that is answered at once, and the log says so the first time. Nothing is ever refused unchecked, so nobody can be locked out, including an owner who shares an address with a guesser behind a proxy.
- What this cannot do: a wait that only wrong guesses see slows a person or script that waits for each answer. A guesser who opens more connections at once than are held is not slowed past that, and nothing that always lets the right password in can slow them. The password's length is the defence; a password under 12 characters is logged at startup and said on Settings.
- `ProxyWatch`: with a password set, a signed-in request (a stranger's header proves nothing) that carries `X-Forwarded-For` while the client address is not one of its entries (the server did not take the visitor's address from it), or carries only `Forwarded` or `X-Real-IP` (which uvicorn does not read), is logged once and said on Settings with how to set `FORWARDED_ALLOW_IPS`. So is the case where every sign-in try in the window came from one address that is not this machine and more than five were wrong. `GET /settings` returns these as `sign_in_notes`.
- Signing out is kept on the server. A session token is `v2.<expires>.<random>.<signature>`; `POST /logout` stores a digest of it in `signed_out` (migration 5) until it would have run out, and `signed_in` refuses it. The table is read into memory at startup (`security.SignedOut`). It is not in `DATA_TABLES`: it is not exported, and deleting everything does not bring a session back. A `v1` cookie from before is accepted until it runs out and can be signed out the same way.
- The cookie is Secure unless the request is plain http from this machine (`COOKIE_SECURE` overrides). HSTS on https.
- `DATA_DIR` 0700, database and secret 0600.

## The roadmap and the direction

Pinned by `tests/test_roadmap_direction.py` and `tests/test_ai_validators.py`.

**The adopted direction is sent with a roadmap draft.** `distill.direction_entries` numbers the sentences of the latest adopted direction section by section and gives each a reference, `d<distillation id>.<n>`. `build_context(..., direction, with_direction=True)` lays them out first in the material and adds them to `texts`, so `validate.roadmap` checks a citation of one like any other: a `d` reference that was not sent is taken off, and a reason or item left with none is removed and counted. An adopted version cannot be edited, so the reference stays good. A draft direction is never sent. `shape.cited` resolves a `d` reference to `{type: "direction", version, section, text, adopted_at, link}` and `rests_on` gains the word `direction`. Only a roadmap may cite one: `_real_refs(..., direction=True)`.

**Each item has a kind, worked out by the server.** `validate.item_kind(cites_direction, cited_kinds, said)`:

| The item cites | Kind |
|---|---|
| a sentence of the adopted direction that is a choice | `follows` |
| a commitment statement, or a direction sentence that only repeats one, and no choice of the direction | `inherited` |
| neither | `untied` (not yet tied to a direction) |
| both | what the model called it (`said`), `follows` if it said nothing |

The model returns `kind` (`follows_direction` or `inherited_obligation`) on each item; it is stored as `said` and settles only the last row. On a draft the kind is not stored. `shape_one` works it out from the live citations each time and returns `kind`, `kind_worked` and `kind_mine`. `kind_mine` is where the PM placed the item (sent back in the edit; any of the three, or empty to leave it to the citations). The PM's choice wins, with one exception: on a roadmap whose own `from_direction` is null nothing is `follows`, neither by the PM's placing nor by a citation added later, even if a direction has been adopted since. The page says that roadmap follows from none and to draft a new one. On adoption `distill.adopt` stores each item's kind as `kind_adopted`, and an adopted roadmap reads that, so an item does not change group when a passage it cited is removed A roadmap adopted before this has none: the first time it is read `shape_one` works each item's group out, stores it with `distillations.keep_record` and reads the stored one from then on. A direction sentence all of whose live citations are commitment statements repeats a promise and is not a choice (`shape.repeats_commitment`; a sentence of the PM's own with no citation is a choice). Its entry in `cited` carries `repeats_commitment: true`, and for `item_kind` it counts as a commitment and not as the direction. The kinds note on the page says so.

**Which direction a roadmap came from.** The stored content carries `from_direction: {id, version}` or `null`; `apply_edit` keeps it. Read out, it is `{id, version, adopted_at, link, newer}` where `newer` is the direction adopted since, if there is one. There is no migration: a roadmap stored before this has no `from_direction` and no `said`, reads as following from no adopted direction, and its items are `inherited` or `untied` from what they cite.

**Route B before the call.** `distill.GO_CALL = {"B": "B5.1"}`. `before_call(conn, route)` gives that item id while its answer has no text or is set aside (`skipped`). `GET /api/distillations?kind=roadmap` also answers `standing: {direction: {id, version, adopted_at, link} | null, before_call: {item_id, question, link} | null}`. While `before_call` is set, the Roadmap screen opens with a sentence and a link to the move, drafting stays possible, the request to the model says to keep to the first version, the server drops every item the model placed under Later and `context_note` says how many, and why. The PM can still add an item of their own under Later. Nothing is disabled. Route A has no entry in `GO_CALL`.

**The interface.** `roadmap.js` groups the items of each horizon under "Follows from your direction", "Inherited obligations" and "Not yet tied to a direction" (headings in words, empty groups not shown), says which direction the roadmap was drafted with or that it follows from none, and offers "Which group" on each item of a draft. Up and Down move an item within its group. `parts.refsRow` leads with "Cites ..." in place of "Rests on ...". `distill.DRAFT_RULE` is the sentence on both screens: a draft is Claude's until adopted, adopting is the PM's act (read each sentence against its line and change the words first), and a citation shows where to check. No edit is required: `direction.js` shows `#untouched-note` beside Adopt while every line is still as drafted, and the button stays. `library.privacyLine` sits in the paste form and the upload form.

**Where sources disagree.** The ASK, DIRECTION and ROADMAP prompts ask Claude to cite both. The server does not check that it did; `form.aiNeverDoes` and the README say so.

**The stand-in.** `FakeLLM._roadmap` calls every item `follows_direction` and cites the direction's "What we will do" and "What is in the way" sentences for items in Next, so the server's decision is what tests and the smoke see.

## Leftovers from the first build (`tests/test_leftovers.py`)

- **PDFs.** `parsing._pdf` counts text as pypdf hands it over (`visitor_text`) and stops inside the page that passes `MAX_TEXT_CHARS`. `_pdf_limits` holds each of pypdf's unpacking limits to `MAX_PDF_STREAM_BYTES` (8 MB: twice the characters one source may hold). pypdf reads a whole page stream before any of its text reaches the text cap, so this limit is what bounds one page: a 16 KB file whose one page unpacks to just under it took about 6 seconds and 140 MB here before it was refused for its text, against 20 seconds and 190 MB at the old limit of a whole upload; a page that passes a limit is refused with a sentence. pypdf's own parsing budget still applies.
- **The adopted direction and the request cap.** In `distill.build_context` the direction's sentences count toward `CONTEXT_CHARS` first and the passages get the room that is left. A sentence that does not fit is not sent and cannot be cited; it keeps its number. The note says how many passages or sentences were left out and that the direction took part of the room.
