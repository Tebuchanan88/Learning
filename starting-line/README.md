# Starting Line

A long-term working notebook for one product manager and one product.

You stand at one of two starting lines: you have taken over a product nobody documented, or you are taking a new product to a market or into an organisation. Starting Line gives you an ordered route of moves. You load what you have (strategy documents, meeting notes, emails, pasted text). Claude reads it, marks the exact lines that matter and files them against the questions on your route. The app shows where sources disagree, answers questions over your material with citations, and drafts a direction and a roadmap that you edit and adopt.

It is not a dashboard. There are no scores or totals. The home screen says, in sentences, what changed and what to do next.

## The rules it keeps

- You write the answers and take the decisions. Claude reads, quotes, questions and drafts from your material. A drafted direction or roadmap is Claude's until you adopt it. Adopting is your act: read each sentence against the line it cites and change the words first. The app does not make you change a word; on Direction it says so when you have not.
- Every line taken from a source is an exact piece of that source's text. The server checks, drops anything that is not, and shows how many it dropped.
- Every sentence in an answer or a direction, and every reason in a roadmap, cites a line from your material or one of your own answers. A roadmap reason may also cite a sentence of the direction you adopted. The server removes those that cite nothing and shows how many it removed.
- Each citation shows where to check. It does not prove the sentence follows from it: the server checks that the cited line exists, not that it supports what was written.
- What a line cites (your guess, told, seen, a document, your adopted direction) is worked out by the server from its citations, never chosen by the model. So is whether a roadmap item follows from your direction, is an inherited obligation, or is not yet tied to a direction.
- A roadmap follows from the direction you adopted. With no adopted direction it is still drafted, and the page says it follows from none. On the new-product starting line the page says there is nothing to schedule until the go, change or stop call, and Claude is asked to keep a draft made before then to the first version.
- Failures are said plainly: what was read, what was not, what was left out of a request because it was too much.

## Run it on your own machine

Needs Python 3.12 or later and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
STARTING_LINE_LOCAL_ONLY=1 uv run uvicorn --factory app.main:create_app
```

Open http://127.0.0.1:8000. `STARTING_LINE_LOCAL_ONLY=1` says: no password, and answer only this machine. With neither that nor `APP_PASSWORD` set, the app answers nobody and says why. Never use local-only mode behind a reverse proxy: to the app, everyone who comes through a proxy on the same machine looks local. A proxy always needs `APP_PASSWORD`.

The default model is `claude-opus-5-6`. It needs 30-day data retention on your Anthropic account; an account set to zero data retention gets an error from the API. Choose another model in Settings or with `STARTING_LINE_MODEL`.

Without Claude credentials everything still works except reading, questions and drafts, which say "No Claude credentials are configured".

To try it with no account at all, set `STARTING_LINE_FAKE_LLM=1`. A stand-in builds its output from your text by fixed rules. It shows how the app works; it says nothing about how Claude reads.

## Settings (environment variables)

| Variable | What it does |
|---|---|
| `APP_PASSWORD` | The password for the one person who uses this. Set it for any deployment, and make it long: wrong guesses are slowed, not locked out. Changing it signs out every browser. |
| `STARTING_LINE_LOCAL_ONLY` | `1` with no password: answer requests made on this machine, addressed to `localhost` or `127.0.0.1`, and nothing else. Not for use behind a proxy. |
| `SECRET_KEY` | Signs the session cookie. Unset: one is generated and kept in `DATA_DIR/secret_key`. |
| `DATA_DIR` | Where the database lives. Default `./data`. |
| `COOKIE_SECURE` | `1` or `0` forces the Secure flag on the cookie. Default: on, except for a plain http request made on the machine itself. Set `0` only to use it over plain http on a network you trust. |
| `FORWARDED_ALLOW_IPS` | Read by uvicorn: the address of your reverse proxy (or `*` when only the proxy can reach the app). Needed behind a proxy so that sign-in throttling sees each visitor's own address, and `X-Forwarded-Proto` is believed. |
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
- Put it behind https (a reverse proxy or your host's TLS). The proxy must send `X-Forwarded-Proto: https` and `X-Forwarded-For`, and the app must be told to believe it: `-e FORWARDED_ALLOW_IPS=<the proxy's address>`. With nginx: `proxy_set_header X-Forwarded-Proto $scheme; proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for; proxy_set_header Host $host;`. Without these the sign-in page says the browser will not keep you signed in, and everyone shares one address for throttling.
- Over https the app sends `Strict-Transport-Security`.
- Keep the `/data` volume. It is the whole workspace.
- Run one process. Reading happens in background threads inside it, and sign-in throttling is held in memory.

## Your data and privacy

- **Where it lives.** One SQLite file, `DATA_DIR/starting-line.db`. Uploaded files are not kept; only their text and file name are.
- **What goes to Claude.** The text of a source when you ask for it to be read; the passages and answers a question, a disagreement check or a draft is built from; the direction you adopted, when a roadmap is drafted; and, for a request for someone's time, their role, their name and your product sentence. All of it goes to the Claude API and is kept there under your Anthropic account's retention setting. Before you load notes, take out any name a person asked you to keep out. The library says this beside the paste and upload boxes. Nothing else leaves the machine, apart from the two typefaces fetched from Google Fonts by your browser.
- **Take a copy.** Settings, "Download everything as one file", or `GET /api/export`: one JSON file with everything.
- **Delete it.** Settings, "Delete everything" (you type your product sentence to confirm), or "Remove this source" for one document. The rows are deleted, deleted pages are overwritten, and the database file is rebuilt and its write-ahead log emptied, so the text is no longer in the file. Copies you made yourself (exports, backups of the volume) are not touched. Removing the `DATA_DIR` folder removes the file itself.
- **Who can read the file.** `DATA_DIR` is set to be readable by the account that runs the app only (directory 0700, files 0600).
- A long document is read in parts of about 12,000 characters, one request to Claude each. The library says how many parts before you start, does not start a source of more than 20 parts without a yes, and has a "Stop reading" button. One source holds at most four million characters of text; split anything longer.

## Files it reads

`.txt` `.md` `.vtt` `.srt` as text; `.eml` (From, To, Date, Subject and the body; attachments are named, not read); `.pdf` (text only, scans are not read); `.docx` (body and tables; headers, footers, footnotes and comments are not read). Up to 20 MB each, and up to four million characters of text.

## Tests

```bash
uv run pytest                 # the API, the grounding rules, the Claude layer against scripted replies
node tests/e2e/smoke.mjs      # a real browser against a real server with the stand-in (needs Playwright)
```

`app/README-internals.md` describes the code.
