"""What the second round of reviews found, each pinned: the debrief keeps the PM's reading out of
the evidence, the brief's basis words, the stand-in never passing as Claude, the belief lines of
the ledger, the order of Today, the question check, the look-again day, the histories, speakers,
what counts as an untouched draft, the PDF limit, the sign-in wait, the needs list on the
direction, and the route content."""
from __future__ import annotations

import asyncio
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from app import clock, db, grounding, parsing, security
from app.ai import reading, schemas, validate
from app.store import debriefs, decisions, statements

from .test_ai_flows import Scripted, read
from .test_sources import NOTES, add

ROOT = Path(__file__).parent.parent
DATA = json.loads((ROOT / "app/content/routes.json").read_text(encoding="utf-8"))
ITEMS = {i["id"]: i for r in DATA["routes"] for s in r["stages"] for i in s["items"]}
SEATS = {c["id"]: c for r in DATA["routes"] for c in r["conversations"]}
JS = {p.name: p.read_text(encoding="utf-8") for p in (ROOT / "app/static/js").rglob("*.js")}


@pytest.fixture
def started_b(client):
    r = client.put("/api/workspace", json={"route": "B", "product": "A booking service for small clinics", "audience": "Sam, my sponsor", "date": "2027-02-01"})
    assert r.status_code == 200, r.text
    return client


# ---- the debrief: what the PM made of it is not what the person said ----

def test_what_surprised_the_pm_is_kept_out_of_the_source_and_goes_to_their_notes(started):
    started.put("/api/seats/ca-sponsor", json={"name": "Helen Marsh", "notes": "She prefers mornings."})
    mine = "I think Helen Marsh would love a rewrite, though nobody decided it."
    out = started.post("/api/seats/ca-sponsor/debrief", json={
        "said": "Helen Marsh said the product is to be held steady until the budget round.", "surprised": mine,
        "asked_for": "", "occurred_on": "2026-12-20"}).json()
    reading.wait()
    source = started.get(f"/api/sources/{out['source']['id']}").json()
    # the PM wrote the notes: the seat holder is who it was with, not its author, and the day is not said twice
    assert source["author"] == "" and source["seat_id"] == "ca-sponsor" and source["title"] == "Debrief: Helen Marsh (Sponsor)"
    assert "rewrite" not in source["text"] and "What surprised you?" not in source["text"]
    assert all("rewrite" not in s["quote"] for s in source["statements"]) and source["statements"]
    # the reading is in the PM's notes for the seat, under the day, after what was there
    assert out["kept_as_note"] is True and "not their words" in out["message"]
    notes = started.get("/api/seats").json()["seats"][0]["notes"]
    assert notes == f"She prefers mornings.\n\nWhat surprised me, 20 Dec 2026: {mine}" and out["seat"]["notes"] == notes
    # nothing of it reaches the brief or a search of the material
    assert "rewrite" not in started.get("/api/brief.md").text
    assert started.post("/api/ai/ask", json={"question": "Who would love a rewrite?"}).json()["answer"] == []


def test_a_debrief_of_only_the_pms_reading_makes_no_source(started):
    out = started.post("/api/seats/ca-manager/debrief", json={"surprised": "I did not expect the budget round to matter this much."})
    assert out.status_code == 201
    out = out.json()
    assert out["source"] is None and out["reading"] is False and out["kept_as_note"] is True
    assert "Nothing was saved to the library" in out["message"]
    assert started.get("/api/sources").json()["sources"] == []
    assert out["seat"]["notes"].startswith("What surprised me, ") and out["seat"]["notes"].endswith("to matter this much.")


def test_the_reader_is_told_who_wrote_a_debrief_and_the_prompts_cannot_be_quoted(started):
    quoted = [schemas.FoundStatement(quote="What did they say?", kind="question", speaker="", when_text="", item_ids=[]),
              schemas.FoundStatement(quote="What did they ask you for?\nA list of the wards still on paper.", kind="request", speaker="", when_text="", item_ids=[]),
              schemas.FoundStatement(quote="A list of the wards still on paper.", kind="request", speaker="", when_text="", item_ids=[])]
    started.app.state.llm = model = Scripted(read=schemas.ReadOut(statements=quoted, mentions=[]), conflicts=schemas.ConflictOut(pairs=[]))
    started.put("/api/seats/ca-manager", json={"name": "Dana Okoro"})
    out = started.post("/api/seats/ca-manager/debrief", json={"said": "The wards were promised the rota view.", "asked_for": "A list of the wards still on paper."}).json()
    reading.wait()
    source = started.get(f"/api/sources/{out['source']['id']}").json()
    # a prompt line is the app's, not the person's: a quote of one, or one that takes one in, is dropped and counted
    assert [s["quote"] for s in source["statements"]] == ["A list of the wards still on paper."] and source["dropped_count"] == 2
    sent = model.calls[0].user
    assert "Author or sender" not in sent
    assert "Written by: the product manager, as their own notes straight after a conversation with the person in the seat \u201cYour line manager\u201d" in sent
    assert "never quote a heading" in sent


def test_a_debrief_saved_before_still_holds_the_pms_reading_and_no_line_is_taken_from_it(started, conn):
    from app.store import sources
    old = ("What did they say?\nPriya Shah said the wards were promised the rota view by March.\n\n"
           "What surprised you?\nI think Priya Shah would love a rewrite of the whole thing.\n\n"
           "What did they ask you for?\nPriya Shah asked for a list of the wards still on paper.")
    s = sources.add(conn, title="Debrief: Priya Shah (Sponsor), 20 Dec 2026", text=old, kind="meeting", author="Priya Shah", occurred_on="2026-12-20", seat_id="ca-sponsor")
    spans = debriefs.not_theirs(old)
    assert [old[a:b].split("\n")[0] for a, b in spans] == ["What did they say?", "What surprised you?", "What did they ask you for?"]
    assert "love a rewrite" in old[spans[1][0]:spans[1][1]] and "asked for a list" not in old[spans[1][0]:spans[1][1]]
    filed = statements.file(conn, s["id"], [
        {"quote": "I think Priya Shah would love a rewrite of the whole thing.", "kind": "opinion", "item_ids": ["A1.1"]},
        {"quote": "Priya Shah asked for a list of the wards still on paper.", "kind": "request", "item_ids": []}])
    assert len(filed["added"]) == 1 and filed["dropped"] == 1
    assert statements.get(conn, filed["added"][0])["quote"].startswith("Priya Shah asked")
    # the same text in an ordinary source is the author's own, and is filed
    plain = sources.add(conn, title="Notes", text=old)
    assert len(statements.file(conn, plain["id"], [{"quote": "I think Priya Shah would love a rewrite of the whole thing.", "kind": "opinion"}])["added"]) == 1
    # an answer cannot quote the PM's reading out of an unread part of the debrief either
    chunk = {"c1": {"source_id": s["id"], "source_title": "Debrief", "start": 0, "text": old, "off_limits": spans}}
    line = [{"text": "A rewrite of the whole thing would be loved.", "refs": [], "quotes": [{"ref": "c1", "quote": "would love a rewrite of the whole thing"}]}]
    assert validate.ask_lines(line, {}, chunk) == ([], 1)


def test_data_from_before_migrates_a_debrief_loses_its_borrowed_author_and_histories_gain_their_clock(tmp_path):
    path = tmp_path / "starting-line.db"
    conn = db.connect(path)
    conn.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
    for number, script in enumerate(db.MIGRATIONS[:5], start=1):
        conn.executescript("BEGIN IMMEDIATE;\n" + script + f"\nINSERT INTO schema_version (version, applied_at) VALUES ({number}, 'then');\nCOMMIT;")
    conn.execute("INSERT INTO sources (title, kind, author, added_at, text, char_count, seat_id) VALUES ('Debrief: Helen Marsh (Sponsor), 20 Dec 2026', 'meeting', 'Helen Marsh', 'then', 'What did they say?\nHold it steady.', 34, 'ca-sponsor')")
    conn.execute("INSERT INTO sources (title, kind, author, added_at, text, char_count) VALUES ('Re: growth', 'email', 'Sam Reyes', 'then', 'Grow it.', 8)")
    conn.execute("INSERT INTO day_one_history (text, replaced_at) VALUES ('A first picture.', '2026-12-01T09:00:00Z')")
    conn.execute("INSERT INTO position_history (text, replaced_at) VALUES ('It is for ward managers.', '2026-12-01T09:00:00Z')")
    conn.close()
    assert db.migrate(path) == len(db.MIGRATIONS) >= 6
    conn = db.connect(path)
    assert [(r["title"], r["author"]) for r in conn.execute("SELECT title, author FROM sources ORDER BY id")] == [
        ("Debrief: Helen Marsh (Sponsor), 20 Dec 2026", ""), ("Re: growth", "Sam Reyes")]
    assert [r["text"] for r in conn.execute("SELECT text FROM day_one_history WHERE typed_at IS NULL")] == ["A first picture."]
    assert conn.execute("SELECT typed_at FROM position_history").fetchone()["typed_at"] is None
    conn.close()


def test_a_title_that_already_ends_with_its_day_is_not_given_it_twice():
    parts = JS["parts.js"]
    assert "export function titleDate(title, date" in parts and "endsWith(date" in parts
    # every place that printed "title, date" goes through it
    assert "[c.source_title, sourceDate(c)]" not in parts and "[s.speaker, s.source_title, sourceDate(s)]" not in parts
    for name in ("people.js", "library.js", "source.js"):
        assert "titleDate(" in JS[name], name


# ---- the brief ----

def test_the_brief_says_what_an_adopted_line_rests_on_as_a_sentence(started):
    read(started, add(started)["id"])
    d = started.post("/api/distill/direction").json()
    started.post(f"/api/distillations/{d['id']}/adopt")
    text = started.get("/api/brief.md").text
    assert "rests on a document" in text and "rests on from" not in text
    from app.services import brief
    assert [f"rests on {v}" for v in brief.RESTS.values()] == ["rests on my guess", "rests on what I was told", "rests on what I saw myself",
                                                             "rests on a document", "rests on my adopted direction"]


# ---- the stand-in never passes as Claude ----

def test_under_the_stand_in_no_sentence_about_the_work_names_claude(started_b):
    c = started_b
    read(c, add(c)["id"])
    d = c.post("/api/distill/roadmap").json()
    assert "This was made by the stand-in" in d["context_note"]
    said = d["context_note"].replace("This was made by the stand-in (STARTING_LINE_FAKE_LLM=1), not by Claude", "")
    assert "Claude" not in said and "so the stand-in was asked to keep to the first version" in said
    assert "Claude" not in c.post("/api/ai/ask", json={"question": "Is the March date realistic?"}).json()["context_note"].replace("not by Claude", "")
    # the pages word the same sentences from what the server recorded with the work
    assert "export const maker = " in JS["parts.js"]
    for name, words in (("library.js", "Nothing Claude returned"), ("library.js", "Claude returned"), ("source.js", "Claude marked"),
                        ("distill.js", "as Claude drafted it"), ("parts.js", "Claude wrote"), ("people.js", "Claude wrote"), ("move.js", "Claude returned")):
        assert words not in JS[name], (name, words)


def test_with_a_real_model_the_same_sentences_still_say_claude(started_b):
    c = started_b
    full = read(c, add(c)["id"])
    ref = f"s{full['statements'][0]['id']}"
    item = schemas.RoadmapItem(kind="inherited_obligation", title="Open it to every clinic", for_whom="", outcome="It is done.",
                               why=[schemas.Line(text="This is the reason on record.", refs=[ref])], open_questions=[])
    c.app.state.llm = Scripted(roadmap=schemas.RoadmapOut(now=[], next=[], later=[item]))
    note = c.post("/api/distill/roadmap").json()["context_note"]
    assert "so Claude was asked to keep to the first version" in note and "Claude placed 1 item under Later" in note


# ---- what must be true ----

B41_EXAMPLE = ("1. Owners will pay monthly: would end it; nothing behind it. 2. Patients will book online without ringing: would end it; one owner thinks so. "
               "3. We can read the practice diary: serious; the engineer says probably. Weakest: 1. The commercial director picked 1 as well.")


def test_the_routes_own_example_splits_into_three_beliefs_with_no_stray_verdict(started_b):
    assert B41_EXAMPLE in ITEMS["B4.1"]["example"]  # word for word what the route shows the PM
    assert decisions.split_beliefs(B41_EXAMPLE) == [
        "Owners will pay monthly: would end it; nothing behind it.",
        "Patients will book online without ringing: would end it; one owner thinks so.",
        "We can read the practice diary: serious; the engineer says probably."]
    internal = re.search(r"Internal: '(.*)'$", ITEMS["B4.1"]["example"]).group(1)
    assert decisions.split_beliefs(internal)[-1] == "HR knows the start date two weeks ahead: seen in the last intake."
    # a second sentence that is part of the belief stays: only a verdict that points at the list's numbers ends it
    assert decisions.split_beliefs("1. Owners will pay. 2. We can read the diary. Risk: serious.") == ["Owners will pay.", "We can read the diary. Risk: serious."]
    started_b.put("/api/answers/B4.1", json={"text": B41_EXAMPLE})
    assert [e["text"] for e in started_b.get("/api/beliefs").json()["items"][0]["entries"]][-1].endswith("the engineer says probably.")


def test_a_reworded_belief_can_take_its_date_with_it_and_today_says_the_line_has_left(started_b):
    c = started_b
    old, new = "Owners will pay monthly: would end it; nothing behind it.", "Owners will pay a monthly fee: would end it; nothing behind it."
    c.put("/api/answers/B4.1", json={"text": f"{old}\nPatients will book from a text."})
    c.put("/api/beliefs", json={"item_id": "B4.1", "text": old, "due_on": "2026-12-28", "outcome_note": "five owners asked"})
    c.put("/api/answers/B4.1", json={"text": f"{new}\nPatients will book from a text."})
    due = [a for a in c.get("/api/today").json()["attention"] if a["kind"] == "belief_due"]
    assert len(due) == 1 and "This line is no longer in your answer." in due[0]["sentence"] and due[0]["link"] == "#ledger"
    # a line still in the answer cannot be moved from; a line that is not in it cannot be moved to
    assert c.post("/api/beliefs/move", json={"item_id": "B4.1", "from_text": "Patients will book from a text.", "to_text": new}).status_code == 422
    assert c.post("/api/beliefs/move", json={"item_id": "B4.1", "from_text": old, "to_text": "Not a line."}).status_code == 422
    assert c.post("/api/beliefs/move", json={"item_id": "A1.1", "from_text": old, "to_text": new}).status_code == 404
    # nothing is written over: a line with a date of its own is refused
    c.put("/api/beliefs", json={"item_id": "B4.1", "text": "Patients will book from a text.", "due_on": "2027-01-10"})
    assert c.post("/api/beliefs/move", json={"item_id": "B4.1", "from_text": old, "to_text": "Patients will book from a text."}).status_code == 422
    moved = c.post("/api/beliefs/move", json={"item_id": "B4.1", "from_text": old, "to_text": new})
    assert moved.status_code == 200, moved.text
    entries = moved.json()["items"][0]["entries"]
    assert [(e["text"], e["due_on"], e["outcome_note"], e["in_answer"]) for e in entries] == [
        (new, "2026-12-28", "five owners asked", True), ("Patients will book from a text.", "2027-01-10", "", True)]
    due = [a for a in c.get("/api/today").json()["attention"] if a["kind"] == "belief_due"]
    assert len(due) == 1 and "monthly fee" in due[0]["sentence"] and "no longer in your answer" not in due[0]["sentence"]
    assert "/beliefs/move" in JS["ledger.js"]


# ---- Today ----

def test_today_says_what_has_a_day_on_it_before_the_lines_to_look_at(started, conn):
    full = read(started, add(started)["id"])
    promise = next(s["id"] for s in full["statements"] if s["kind"] == "commitment")
    started.post("/api/decisions", json={"text": "Told Priya she will have an answer.", "decided_on": "2026-12-01", "look_again_on": "2026-12-02"})
    statements.update(conn, promise, due_on=(clock.today() + timedelta(days=3)).isoformat())  # a day that is coming, not one that has come
    conn.execute("UPDATE sources SET status = 'failed', error = 'It stopped' WHERE id = ?", (full["id"],))
    kinds = [a["kind"] for a in started.get("/api/today").json()["attention"]]
    assert kinds[0] == "decision_look_again" and kinds[1] == "source_failed"
    assert kinds.index("commitment_due") == 2 and all(k == "unanswered_lines" for k in kinds[3:]) and len(kinds) > 3


# ---- the check of the PM's own questions ----

def test_a_comment_on_words_two_questions_share_is_dropped_not_put_on_the_first():
    c = lambda quoted, problem="hypothetical", reworded="": {"quoted": quoted, "problem": problem, "reworded": reworded}  # noqa: E731
    lines, dropped, _ = validate.question_comments([c("pay")], "How much do you pay now?\nWould you pay for exports?")
    assert [l["comments"] for l in lines] == [[], []] and dropped == 1  # three characters say nothing about which question
    text = "Would you use reminders?\nWould you pay for exports?"
    lines, dropped, _ = validate.question_comments([c("Would you"), c("Would you")], text)
    assert [l["comments"] for l in lines] == [[], []] and dropped == 2
    # part of one question, long enough and in that question only: kept on it
    lines, dropped, _ = validate.question_comments([c("pay for exports")], text)
    assert [len(l["comments"]) for l in lines] == [0, 1] and dropped == 0 and lines[1]["comments"][0]["quoted"] == "pay for exports"
    assert text[lines[1]["comments"][0]["start"]:lines[1]["comments"][0]["end"]] == "pay for exports"
    # a whole question is that question, however short, and the same one written twice gets one comment each
    lines, dropped, _ = validate.question_comments([c("Why?", "opinion")], "Why?\nWhen did it last happen?")
    assert [len(l["comments"]) for l in lines] == [1, 0] and dropped == 0
    lines, dropped, _ = validate.question_comments([c("Would you use it?"), c("Would you use it?")], "Would you use it?\nWould you use it?")
    assert [len(l["comments"]) for l in lines] == [1, 1] and dropped == 0


# ---- a decision's day to look again ----

def test_a_look_again_day_before_the_decision_is_refused_on_a_change_too(started):
    d = started.post("/api/decisions", json={"text": "Hold the import as it is.", "decided_on": "2026-12-24"}).json()
    r = started.patch(f"/api/decisions/{d['id']}", json={"look_again_on": "2020-01-01"})
    assert r.status_code == 422 and r.json()["error"]["message"].startswith("The day to look again is before the day it was decided.")
    assert started.get("/api/decisions").json()["decisions"][0]["look_again_on"] is None
    assert started.patch(f"/api/decisions/{d['id']}", json={"look_again_on": "2026-12-24"}).json()["look_again_on"] == "2026-12-24"
    assert started.patch(f"/api/decisions/{d['id']}", json={"look_again_on": ""}).json()["look_again_on"] is None


# ---- histories ----

def test_one_long_sitting_is_one_entry_and_half_typed_words_are_not_kept(started):
    started.put("/api/workspace", json={"day_one": "A first picture.", "position": "It is for ward managers."})
    started.put("/api/answers/A1.1", json={"text": "Grow it."})
    clock.advance(minutes=20)
    for minutes, words in ((0, "B"), (5, "B more"), (6, "B more and more"), (6, "B more and more still")):  # 17 minutes of typing, never ten apart
        clock.advance(minutes=minutes)
        started.put("/api/workspace", json={"day_one": words, "position": words})
        started.put("/api/answers/A1.1", json={"text": words})
    assert [h["text"] for h in started.get("/api/workspace/day-one-history").json()["history"]] == ["A first picture."]
    assert [h["text"] for h in started.get("/api/workspace/position-history").json()["history"]] == ["It is for ward managers."]
    assert [h["text"] for h in started.get("/api/answers/A1.1/history").json()["history"]] == ["B more and more still", "Grow it."]
    # a pause of more than ten minutes ends the sitting: the finished wording is then kept
    clock.advance(minutes=11)
    started.put("/api/workspace", json={"day_one": "C"})
    assert [h["text"] for h in started.get("/api/workspace/day-one-history").json()["history"]] == ["B more and more still", "A first picture."]


# ---- speakers ----

def test_a_name_only_inside_the_passage_or_on_an_attendee_line_is_not_the_speaker():
    pad = "The rest of the meeting was about the budget and nothing else of note was said by anybody. " * 5
    told = grounding.SourceText(pad + "\n\nWe told Anna Lee the date is fixed for good.\n\n" + pad)
    span = told.locate("We told Anna Lee the date is fixed for good.")
    assert told.name_near("Anna Lee", span) is None  # she was told; she did not say it
    said = grounding.SourceText(pad + "\n\nAnna Lee said the date is fixed for good.\n\n" + pad)
    assert said.name_near("Anna Lee", said.locate("Anna Lee said the date is fixed for good.")) == "Anna Lee"
    turn = grounding.SourceText("Anna Lee: the date is fixed for good.")
    assert turn.name_near("Anna Lee", turn.locate("Anna Lee: the date is fixed for good.")) == "Anna Lee"
    notes = grounding.SourceText("Attendees: Anna Lee, Ben Ortiz\n\nThe export will ship by March for certain.")
    span = notes.locate("The export will ship by March for certain.")
    assert notes.name_near("Anna Lee", span) is None and notes.name_near("Ben Ortiz", span) is None
    # written beside the line and not only in the roll call: still an attribution
    both = grounding.SourceText("Attendees: Anna Lee, Ben Ortiz\n\nBen Ortiz: the export will ship by March for certain.")
    assert both.name_near("Ben Ortiz", both.locate("the export will ship by March for certain.")) == "Ben Ortiz"


# ---- an untouched draft ----

def test_taking_a_drafted_line_or_item_out_is_a_change(started):
    read(started, add(started)["id"])
    started.put("/api/answers/A1.1", json={"text": "Held steady until the budget round.", "basis": "told", "source": "Sam"})
    d = started.post("/api/distill/direction").json()
    lines = [(name, l) for name, ls in d["content"]["sections"].items() for l in ls]
    assert d["untouched"] is True and len(lines) >= 2 and d["content"]["drafted_count"] == len(lines)
    body = json.loads(json.dumps(d["content"]))
    body["sections"][lines[0][0]].pop(0)
    after = started.put(f"/api/distillations/{d['id']}", json={"content": body}).json()
    assert after["untouched"] is False and after["content"]["drafted_count"] == len(lines)
    assert started.put(f"/api/distillations/{d['id']}", json={"content": d["content"]}).json()["untouched"] is False  # put back: now the PM's own line
    adopted = started.post(f"/api/distillations/{d['id']}/adopt").json()
    assert adopted["untouched"] is False

    r = started.post("/api/distill/roadmap").json()
    items = [i for h in ("now", "next", "later") for i in r["content"]["horizons"][h]]
    assert r["untouched"] is True and len(items) >= 2
    body = json.loads(json.dumps(r["content"]))
    horizon = next(h for h in ("now", "next", "later") if body["horizons"][h])
    body["horizons"][horizon].pop(0)
    after = started.put(f"/api/distillations/{r['id']}", json={"content": body}).json()
    assert after["untouched"] is False
    assert started.post(f"/api/distillations/{r['id']}/adopt").json()["untouched"] is False
    assert "nothing was taken out first" in JS["distill.js"]


# ---- the needs list on the direction ----

def test_the_needs_list_is_the_pms_alone_and_stands_from_one_draft_to_the_next(started):
    started.put("/api/answers/A1.1", json={"text": "Held steady until the budget round.", "basis": "told", "source": "Sam"})
    started.app.state.llm = model = Scripted(direction=lambda call: schemas.DirectionOut(
        value=[schemas.Line(text="Held steady until the budget round.", refs=["a:A1.1"])], in_the_way=[], will_do=[], will_not_do=[], change_my_mind=[], gaps=[]))
    d = started.post("/api/distill/direction").json()
    assert d["content"]["needs"] == []
    body = {**d["content"], "needs": [{"text": "  I need to see who swapped  before Monday. "}, {"text": ""}, "Stop ringing round at six."]}
    saved = started.put(f"/api/distillations/{d['id']}", json={"content": body}).json()
    assert saved["content"]["needs"] == [{"text": "I need to see who swapped before Monday."}, {"text": "Stop ringing round at six."}]
    assert saved["untouched"] is True  # the list is theirs; no drafted word was changed
    # an edit that does not send the list leaves it as it is
    without = {k: v for k, v in d["content"].items() if k != "needs"}
    assert len(started.put(f"/api/distillations/{d['id']}", json={"content": without}).json()["content"]["needs"]) == 2
    adopted = started.post(f"/api/distillations/{d['id']}/adopt").json()
    assert len(adopted["content"]["needs"]) == 2 and "swapped" not in started.get("/api/workspace").json()["position"]
    # a new draft starts with the list as it stood, and no model was shown it or asked for it
    again = started.post("/api/distill/direction").json()
    assert [n["text"] for n in again["content"]["needs"]] == ["I need to see who swapped before Monday.", "Stop ringing round at six."]
    assert all("swapped" not in call.user and "swapped" not in json.dumps(call.payload) for call in model.calls)
    assert "needs" not in schemas.DirectionOut.model_fields
    assert 'id: "needs"' in JS["direction.js"] and "What they need, in their words" in JS["direction.js"]
    assert "What they need, in their words" in next(s["does"] for s in DATA["form"]["screens"] if s["name"] == "Direction")


# ---- limits ----

def test_one_pdf_stream_may_unpack_to_no_more_than_a_page_of_text_can_need():
    from app.config import MAX_TEXT_CHARS, MAX_UPLOAD_BYTES
    assert parsing.MAX_PDF_STREAM_BYTES == 2 * MAX_TEXT_CHARS < MAX_UPLOAD_BYTES


def test_wrong_guesses_sent_at_once_from_one_address_wait_in_turn():
    t = security.Throttle()
    for _ in range(security.MAX_FAILURES):
        assert t.failed("10.0.0.9", now=1000) == 0
    waits = [t.failed("10.0.0.9", now=1000) for _ in range(8)]
    assert waits == [2, 4, 8, 16, 32, 60, 60, 60]
    delays = [t.hold("10.0.0.9", w, now=50.0) for w in waits]  # all eight arrive together
    assert delays == [2, 6, 14, 30, 62, 122, 182, 242]  # each after the ones before it: as long as eight in turn
    assert t.hold("10.0.0.7", 2, now=50.0) == 2  # another address does not wait behind them
    # no one answer is held longer than the limit, and a guesser who waits for each answer is slowed as before
    assert t.hold("10.0.0.9", 60, now=50.0) == 302 and security.Throttle(max_queue=100).hold("a", 500, now=0.0) == 100
    for _ in range(9):
        t.release("10.0.0.9")
    assert t.hold("10.0.0.9", 60, now=51.0) == 60


def test_parallel_wrong_passwords_are_all_held_and_the_right_one_still_signs_in_at_once(make_client):
    c = make_client(password="a long enough password")
    held = []

    async def no_sleep(seconds):
        held.append(seconds)
        await asyncio.sleep(0)
    c.app.state.throttle.sleep = no_sleep
    for _ in range(security.MAX_FAILURES + 3):
        assert c.post("/api/login", json={"password": "guess"}).status_code == 401
    assert held == [2, 4, 8]  # one after another, each answer waits its own time and no longer
    assert c.post("/api/login", json={"password": "a long enough password"}).status_code == 200
    assert held == [2, 4, 8]


# ---- the route content ----

def _move(item_id: str, words: str) -> dict:
    return next(m for m in ITEMS[item_id]["moves"] if words in m["text"])


def test_what_a_named_person_fears_is_not_asked_for_in_an_answer_that_feeds_the_brief(started):
    item = ITEMS["A4.3"]
    assert set(item["feeds"]) & {"a-works", "a-open", "a-asks"}  # this answer is printed in the brief
    for key in ("goodAnswer", "trap", "answerPrompt", "example"):
        assert "Your notes" in item[key], key
    assert "private list of names" not in item["goodAnswer"] and "by role" in item["goodAnswer"] and "by role" in item["answerPrompt"]
    assert "never go in the shared brief" not in item["trap"]
    # the place the route points to is really out of the brief: a seat's notes are not printed in it
    seat = next(c["id"] for c in DATA["routes"][0]["conversations"] if c["who"] == "A person whose 'no' stops things")
    started.put(f"/api/seats/{seat}", json={"notes": "Fears being blamed for the next audit finding."})
    assert "audit finding" not in started.get("/api/brief.md").text
    assert "Your notes" in JS["people.js"]


def test_the_time_limit_is_the_sponsors_on_every_card_that_names_one():
    cut = _move("B5.2", "cut")["text"]
    assert "past a quarter" not in cut and "the time limit your sponsor gave at the call" in cut and "their decision" in cut
    moves = ITEMS["B5.1"]["moves"]
    assert moves[5]["kind"] == "decide" and moves[5]["text"].startswith("Before you choose, and before you take anything to the sponsor.")
    assert "set further down this card" in moves[1]["text"]
    assert [m["kind"] for m in moves[:5]] == ["look", "decide", "ask", "ask", "try"]  # nothing was moved: ticks keep their place


def test_the_stuck_decision_keeps_to_the_first_month_rule_and_the_trap_names_the_exception():
    assert "it can be undone" in _move("A4.2", "stuck waiting on someone")["text"] and "whoever signs" in _move("A4.2", "stuck waiting on someone")["text"]
    assert "settle it, do not promise it" in ITEMS["A4.2"]["trap"]
    assert ", and which claims" not in ITEMS["A4.2"]["answerPrompt"]


def test_answer_prompts_ask_for_what_their_good_answers_expect():
    assert "why it might fail" in ITEMS["A5.2"]["answerPrompt"] and "who else will argue for it" in ITEMS["A5.2"]["answerPrompt"]


def test_the_routes_own_asks_pass_its_own_question_check():
    asks = [m["text"] for i in ITEMS.values() for m in i["moves"] if m["kind"] == "ask"]
    assert not [a for a in asks if "what went wrong" in a]            # presupposes that something did
    assert not [a for a in asks if "will say so when I am not" in a]  # a prediction about someone else


def test_the_buyer_outside_the_organisation_is_told_where_the_notes_go():
    buyer = _move("A3.3", "that recent buyer")["text"]
    assert "Open with the line you use with the people you watch (the first item of this stage)" in buyer and "take their name out" in buyer
    first = DATA["routes"][0]["stages"][2]["items"][0]
    assert first["id"] == "A3.1" and any("AI tool" in m["text"] for m in first["moves"])


def test_a_date_given_to_someone_is_looked_at_before_it_falls_due():
    for item_id in ("A1.3", "A2.3"):
        assert "two days before" in _move(item_id, "on the Ledger")["text"], item_id
    assert "on the Ledger" in _move("A5.6", "Write both dates down")["text"]


def test_the_words_about_the_app_are_true_of_it():
    screens = {s["name"]: s["does"] for s in DATA["form"]["screens"]}
    assert "with the days until it" in screens["Today"] and "until(ws.date)" in JS["today.js"]
    assert "how many of the cited lines you have not yet reviewed" in DATA["form"]["aiNeverDoes"][4]
    assert "added to your notes for the seat" in screens["Debrief"]
    how = DATA["tool"]["howItWorks"]
    assert "A first guess is fine" in how[0] and "Where the route says 'told once'" in how[3] and "what surprised you stays in your notes" in how[2]


def test_a_seats_sheet_lists_its_items_in_route_order():
    order = {i: n for n, i in enumerate(ITEMS)}
    for seat_id in ("cb-firstusers", "ca-lead"):
        ids = SEATS[seat_id]["itemIds"]
        assert ids == sorted(ids, key=order.get), seat_id


def test_a_two_week_pace_says_what_waits_and_the_additions_a_pressed_pm_can_leave_are_marked():
    assert "If it is two weeks, the seven moves named in the route's promise are the route; the rest waits." in ITEMS["A1.3"]["moves"][0]["text"]
    assert "seven moves cannot be skipped" in DATA["routes"][0]["promise"]
    assert "If there is time, give me two or three different ways" in ITEMS["A5.1"]["moves"][6]["text"]
    assert ITEMS["A5.1"]["moves"][7]["text"].startswith("Reach, in words, if there is time:")
    assert "for one thing only, which is roughly who the one thing touches" not in ITEMS["A5.1"]["moves"][7]["text"]
    assert "can go in the note you send the same day" in SEATS["ca-sponsor"]["when"]


def test_quotes_inside_an_example_are_double():
    assert "''" not in ITEMS["B6.3"]["example"] and ITEMS["B6.3"]["example"].endswith("missed call.\"'")
