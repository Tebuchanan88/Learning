# Starting Line

A long-term working notebook for one product manager and one product.

You stand at one of two starting lines: you have taken over a product nobody documented, or you are taking a new product to a market or into an organisation. Starting Line gives you an ordered route of moves. You load what you have (strategy documents, meeting notes, emails, pasted text). Claude reads it, marks the exact lines that matter and files them against the questions on your route. The app shows where sources disagree, answers questions over your material with citations, and drafts a direction and a roadmap that you edit and adopt.

It is not a dashboard. There are no scores or totals. The home screen says, in sentences, what changed and what to do next.

## The rules it keeps

- You write the answers and take the decisions. Claude reads, quotes, questions and drafts from your material. A drafted direction or roadmap is Claude's until you adopt it. Adopting is your act: read each sentence against the line it cites and change the words first. The app does not make you change a word; Direction and Roadmap say so when you have neither changed a word nor taken anything out, and the adopted version records it. The direction also holds a list of what people need, in their words, which only you write.
- Every line taken from a source is an exact piece of that source's text. The server checks, drops anything that is not, and shows how many it dropped.
- Every sentence in an answer or a direction, and every reason in a roadmap, cites a line from your material or one of your own answers. A roadmap reason may also cite a sentence of the direction you adopted. The server removes those that cite nothing and shows how many it removed.
- Each citation shows where to check. It does not prove the sentence follows from it: the server checks that the cited line exists, not that it supports what was written.
- A speaker's name is kept only when it is written near the line: in the same paragraph, or within 200 characters of it. A name that is only inside the line itself as someone spoken about, or only on a line listing who attended, does not count. It shows as "attributed to" until you confirm it in one press, or take it off.
- A debrief is your notes of a conversation, not the other person's writing. What they said and what they asked for are read like any source. What surprised you is your own reading: it is never sent, marked or cited, and is kept in your notes for that person. No line is marked on the debrief's own prompts.
- An opinion is not a fact. Claude is asked to file a compliment, an intention or a promise in passing as an opinion. A drafted sentence that cites nothing but opinions is kept and marked "Rests on an opinion only."
- Every draft and every answer says in a sentence how many of the lines it cites you have not yet kept or dismissed.
- Where sources disagree, Claude is asked to cite both, in an answer, a direction draft and a roadmap draft. The server does not check that it did.
- What a line cites (your guess, told, seen, a document, your adopted direction) is worked out by the server from its citations, never chosen by the model. So is whether a roadmap item follows from your direction, is an inherited obligation, or is not yet tied to a direction.
- A roadmap follows from the direction you adopted. With no adopted direction it is still drafted, and the page says it follows from none. On the new-product starting line the page says there is nothing to schedule until the go, change or stop call, Claude is asked to keep a draft made before then to the first version, and the server drops anything it placed under Later and says how many.
- A roadmap item that cites only a sentence of your direction which itself repeats a commitment already made is shown as an inherited obligation, not as a choice. Where you place an item yourself wins. Once adopted, an item stays in its group.
- The ledger also holds the decisions you file yourself, with the day and a day to look again, and on the new-product starting line what you said must be true, with the day each test falls due. Today says when one arrives. Where you stand and what you were told on day one keep what they said before.
- Failures are said plainly: what was read, what was not, what was left out of a request because it was too much.

## Run it on your own machine

Needs Python 3.12 or later and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
STARTING_LINE_LOCAL_ONLY=1 uv run uvicorn --factory app.main:create_app
```

Open http://127.0.0.1:8000. `STARTING_LINE_LOCAL_ONLY=1` says: no password, and answer only this machine. With neither that nor `APP_PASSWORD` set, the app answers nobody and says why. Never use local-only mode behind a reverse proxy: to the app, everyone who comes through a proxy on the same machine looks local. So in local-only mode a request that carries a forwarding header (`X-Forwarded-For`, `Forwarded`, `X-Real-IP`) is refused, with a sentence saying why. A proxy always needs `APP_PASSWORD`.

The default model is `claude-opus-5-6`. It needs 30-day data retention on your Anthropic account; an account set to zero data retention gets an error from the API. Choose another model in Settings or with `STARTING_LINE_MODEL`.

Without Claude credentials everything still works except reading, questions and drafts, which say "No Claude credentials are configured".

To try it with no account at all, set `STARTING_LINE_FAKE_LLM=1`. A stand-in builds its output from your text by fixed rules. It shows how the app works; it says nothing about how Claude reads. What it makes says it was made by the stand-in, never by a Claude model.

## Settings (environment variables)

| Variable | What it does |
|---|---|
| `APP_PASSWORD` | The password for the one person who uses this. Set it for any deployment, and make it long. The right password always signs in at once; after five wrong ones from an address, the answer to each further wrong one is held back, from 2 seconds up to 60, and wrong ones sent side by side from one address wait in turn (up to ten minutes for any one answer). Nobody is ever locked out, so the length of the password is what stops guessing: Settings says so when it is under 12 characters. Changing it signs out every browser. |
| `STARTING_LINE_LOCAL_ONLY` | `1` with no password: answer requests made on this machine, addressed to `localhost` or `127.0.0.1`, and nothing else. Not for use behind a proxy. |
| `SECRET_KEY` | Signs the session cookie. Unset: one is generated and kept in `DATA_DIR/secret_key`. |
| `DATA_DIR` | Where the database lives. Default `./data`. |
| `COOKIE_SECURE` | `1` or `0` forces the Secure flag on the cookie. Default: on, except for a plain http request made on the machine itself. Set `0` only to use it over plain http on a network you trust. |
| `FORWARDED_ALLOW_IPS` | Read by uvicorn: the address of your reverse proxy (or `*` when only the proxy can reach the app). Needed behind a proxy so that each visitor's wrong passwords slow that visitor only, and `X-Forwarded-Proto` is believed. Without it every visitor looks like the proxy; the right password still signs in at once, but a wrong one waits longer because of everyone else's. The app notices this once you are signed in, says so in its log the first time and on the Settings page, and names the address to set. |
| `ANTHROPIC_API_KEY` | A Claude API key, if you do not use `ant auth login`. |
| `STARTING_LINE_MODEL` | The Claude model. Default `claude-opus-5-6`. Settings in the app overrides it. |
| `STARTING_LINE_FAKE_LLM` | `1` uses the stand-in instead of Claude. |

`.env.example` lists the same. The app does not read a `.env` file itself; pass the variables in the environment (`docker run --env-file .env` does).

## Deploy

```bash
docker build -t starting-line .
docker run -p 8000:8000 -v starting-line-data:/data \
  -e APP_PASSWORD='a long password' -e ANTHROPIC_API_KEY=... starting-line
```

- Set `APP_PASSWORD`, a long one. Without it nothing is served.
- Put it behind https (a reverse proxy or your host's TLS). The proxy must send `X-Forwarded-Proto: https` and `X-Forwarded-For`, and the app must be told to believe it: `-e FORWARDED_ALLOW_IPS=<the proxy's address>`. With nginx: `proxy_set_header X-Forwarded-Proto $scheme; proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for; proxy_set_header Host $host;`. Without these the sign-in page says the browser will not keep you signed in, and everyone shares one address for the wait after a wrong password. Settings then tells you which address to put in `FORWARDED_ALLOW_IPS`.
- Over https the app sends `Strict-Transport-Security`.
- Keep the `/data` volume. It is the whole workspace.
- Run one process. Reading happens in background threads inside it, and the count of wrong passwords is held in memory.
- Signing out ends the session on the server: a copy of the cookie stops working, and stays stopped after a restart. Other browsers stay signed in.

## Your data and privacy

- **Where it lives.** One SQLite file, `DATA_DIR/starting-line.db`. Uploaded files are not kept; only their text and file name are.
- **What goes to Claude.** The text of a source when you ask for it to be read; the passages and answers a question, a disagreement check or a draft is built from; the direction you adopted, when a roadmap is drafted; for a request for someone's time, their role, their name and your product sentence; what they said and what they asked for in a debrief you save on a person's page, which is read like any source (what surprised you is not sent); and your own questions, with the seat's role, when you ask for them to be checked. All of it goes to the Claude API and is kept there under your Anthropic account's retention setting. Before you load notes, take out any name a person asked you to keep out. The library says this beside the paste and upload boxes. Nothing else leaves the machine, apart from the two typefaces fetched from Google Fonts by your browser.
- **Take a copy.** Settings, "Download everything as one file", or `GET /api/export`: one JSON file with everything.
- **Delete it.** Settings, "Delete everything" (you type your product sentence to confirm), or "Remove this source" for one document. The rows are deleted, deleted pages are overwritten, and the database file is rebuilt and its write-ahead log emptied, so the text is no longer in the file. If the file could not be rebuilt because something else was using it, the delete says so and the rebuild is tried again after the next delete. On a machine whose SQLite is older than 3.42 the search index cannot overwrite deleted words as it goes; Settings says so, and they leave the file when it is rebuilt. Copies you made yourself (exports, backups of the volume) are not touched. Removing the `DATA_DIR` folder removes the file itself.
- **Who can read the file.** `DATA_DIR` is set to be readable by the account that runs the app only (directory 0700, files 0600).
- A long document is read in parts of about 12,000 characters, one request to Claude each. The library says how many parts before you start, does not start a source of more than 20 parts without a yes, and has a "Stop reading" button. One source holds at most four million characters of text; split anything longer.

## Files it reads

`.txt` `.md` `.vtt` `.srt` as text; `.eml` (From, To, Date, Subject and the body; attachments are named, not read); `.pdf` (text only, scans are not read; reading stops inside the page that takes the text past the limit, and a page that unpacks to more than 8 MB, far more than a page of text needs, is refused); `.docx` (body and tables; headers, footers, footnotes and comments are not read). Up to 20 MB each, and up to four million characters of text.

## Tests

```bash
uv run pytest                 # the API, the grounding rules, the Claude layer against scripted replies
node tests/e2e/smoke.mjs      # a real browser against a real server with the stand-in (needs Playwright)
```

`app/README-internals.md` describes the code.
