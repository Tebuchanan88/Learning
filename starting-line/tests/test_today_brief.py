from __future__ import annotations

import json

from app import clock
from app.store import conflicts, distillations, sources, statements

NOTES = "Sam Reyes said the product is held steady until September.\n\nPriya Shah: we promised the wards the rota view by March."


def kinds(client) -> list[str]:
    return [a["kind"] for a in client.get("/api/today").json()["attention"]]


def test_today_before_setup(client):
    t = client.get("/api/today").json()
    assert t["setup_needed"] is True and t["next_move"] is None and t["attention"] == []


def test_next_move_follows_the_first_two_days_then_the_route(started):
    content = started.get("/api/content").json()["routes"][0]
    path = content["twoDayPath"]
    t = started.get("/api/today").json()
    assert t["setup_needed"] is False and t["attention"] == []
    assert t["next_move"]["item_id"] == path[0] and t["next_move"]["link"] == f"#move/{path[0]}"
    started.put(f"/api/answers/{path[0]}", json={"text": "Hold it steady."})
    started.put(f"/api/answers/{path[1]}", json={"skipped": True})
    started.put(f"/api/answers/{path[2]}", json={"waiting": True})
    assert started.get("/api/today").json()["next_move"]["item_id"] == path[3]
    for stage in content["stages"]:
        for item in stage["items"]:
            started.put(f"/api/answers/{item['id']}", json={"skipped": True})
    assert started.get("/api/today").json()["next_move"] is None


def test_attention_is_sentences_computed_from_the_record(started, conn):
    started.put("/api/answers/A1.1", json={"text": "We are growing it."})
    clock.advance(minutes=5)
    s = started.post("/api/sources", json={"title": "Steering notes", "text": NOTES}).json()
    assert kinds(started) == ["source_unread"]

    sources.start_read(conn, s["id"], fresh=True)
    made = statements.file(conn, s["id"], [
        {"quote": "the product is held steady until September", "kind": "decision", "item_ids": ["A1.1", "A1.2"]},
        {"quote": "we promised the wards the rota view by March", "kind": "commitment", "item_ids": ["A1.3"]},
    ])["added"]
    sources.chunk_done(conn, sources.chunks(conn, s["id"])[0]["id"])
    sources.finish_read(conn, s["id"])
    t = started.get("/api/today").json()
    # A1.1 is answered, so its new line may change it; A1.2 and A1.3 are not, and the documents already speak to them
    assert [a["kind"] for a in t["attention"]] == ["new_statements", "unanswered_lines", "unanswered_lines"]
    assert t["attention"][1]["sentence"].startswith("\u201cSteering notes\u201d has lines on a question you have not answered: ")
    line = t["attention"][0]
    assert line["link"] == "#move/A1.1" and "“Steering notes”" in line["sentence"] and "may change your answer" in line["sentence"]

    conflicts.add(conn, "A1.1", made[0], b_answer_item_id="A1.1")
    statements.update(conn, made[1], due_on=(clock.today()).isoformat())
    t = started.get("/api/today").json()
    # what has a day on it that has come is said first, then the disagreement, then the lines to look at
    assert [a["kind"] for a in t["attention"]] == ["commitment_due", "conflict", "new_statements", "unanswered_lines", "unanswered_lines"]
    assert "disagrees with your answer" in t["attention"][1]["sentence"] and "Who could settle this?" in t["attention"][1]["sentence"]
    assert "is due today" in t["attention"][0]["sentence"] and t["attention"][0]["link"] == "#ledger"

    # The PM deals with each: changes the answer, settles the conflict, moves the date out, dismisses nothing.
    clock.advance(minutes=20)
    started.put("/api/answers/A1.1", json={"text": "Held steady until September."})
    started.patch(f"/api/conflicts/{started.get('/api/conflicts').json()['conflicts'][0]['id']}", json={"status": "settled"})
    started.patch(f"/api/statements/{made[1]}", json={"due_on": "2099-01-01"})
    assert kinds(started) == ["unanswered_lines", "unanswered_lines"]
    for statement_id in made:  # the lines on questions not answered yet are looked at and kept
        started.patch(f"/api/statements/{statement_id}", json={"status": "kept"})
    assert kinds(started) == []

    started.patch(f"/api/statements/{made[1]}", json={"due_on": "2020-01-01"})
    assert "was due on 1 Jan 2020" in started.get("/api/today").json()["attention"][0]["sentence"]
    started.patch(f"/api/statements/{made[1]}", json={"status": "dismissed"})
    assert kinds(started) == []


def test_failed_source_says_what_was_read(started, conn):
    s = started.post("/api/sources", json={"title": "Board pack", "text": NOTES}).json()
    sources.start_read(conn, s["id"], fresh=True)
    sources.fail_read(conn, s["id"], "The Claude request failed", chunk_id=sources.chunks(conn, s["id"])[0]["id"])
    a = started.get("/api/today").json()["attention"]
    assert [x["kind"] for x in a] == ["source_failed"]
    assert a[0]["sentence"] == "“Board pack” could not be read in full. The Claude request failed. None of it was read. You can try again."
    assert a[0]["link"] == f"#library/{s['id']}"


def test_adopted_direction_falls_behind_newer_material(started, conn):
    started.put("/api/answers/A1.1", json={"text": "Hold."})
    d = distillations.create(conn, "direction", {"value": []}, model="fake")
    assert distillations.update_content(conn, d["id"], {"value": [{"text": "x", "refs": ["a:A1.1"]}]})["content"]["value"]
    distillations.adopt(conn, d["id"])
    assert distillations.latest_adopted(conn, "direction")["version"] == 1
    assert kinds(started) == []
    clock.advance(days=2)
    started.post("/api/sources", json={"title": "New email", "text": NOTES})
    a = started.get("/api/today").json()["attention"]
    behind = next(x for x in a if x["kind"] == "direction_behind")
    assert "before “New email” was added" in behind["sentence"] and behind["link"] == "#direction"
    try:
        distillations.update_content(conn, d["id"], {})
        raise AssertionError("an adopted version must not change")
    except ValueError:
        pass
    assert distillations.create(conn, "direction", {})["version"] == 2


def test_since_you_were_last_here_is_what_the_app_did_not_what_the_pm_did(started, conn):
    started.post("/api/workspace/seen")
    started.put("/api/answers/A1.1", json={"text": "Hold."})
    s = started.post("/api/sources", json={"title": "Late email", "text": NOTES}).json()
    assert started.get("/api/today").json()["since"] == []  # their own clicks are not news to them
    clock.advance(minutes=5)
    started.post("/api/workspace/seen")  # still the same sitting
    sources.start_read(conn, s["id"], fresh=True)
    sources.chunk_done(conn, sources.chunks(conn, s["id"])[0]["id"])
    sources.finish_read(conn, s["id"])
    assert [e["kind"] for e in started.get("/api/today").json()["since"]] == ["source_read"]
    clock.advance(minutes=10)
    started.post("/api/workspace/seen")  # the page says it is still open, or that it is being left: the sitting ends here
    clock.advance(hours=3)
    other = started.post("/api/sources", json={"title": "Read overnight", "text": NOTES}).json()
    sources.start_read(conn, other["id"], fresh=True)
    sources.fail_read(conn, other["id"], "The Claude request failed.")
    clock.advance(days=80)
    started.post("/api/workspace/seen")  # back after a long break: only what happened after the last sitting ended
    today = started.get("/api/today").json()
    assert [e["kind"] for e in today["since"]] == ["source_failed"] and today["since"][0]["ref"] == f"#library/{other['id']}"
    assert today["since_left_out"] == 0


def test_brief_is_the_pms_words_with_gaps_said_plainly(started):
    assert started.get("/api/brief").status_code == 200
    started.put("/api/answers/A1.1", json={"text": "Hold it steady until September.", "basis": "told", "source": "Sam"})
    started.put("/api/workspace", json={"position": "It earns its keep on the wards."})
    brief = started.get("/api/brief").json()
    assert brief["name"] == "Takeover brief" and brief["audience"] == "Sam, my sponsor"
    mandate = next(s for s in brief["sections"] if s["id"] == "a-mandate")
    assert mandate["gap"] is None
    assert {"item_id": "A1.1", "text": "Hold it steady until September.", "basis": "told", "basis_text": "told by Sam"} in mandate["paras"]
    position = next(s for s in brief["sections"] if s["id"] == "a-position")
    assert position["paras"][0] == {"item_id": None, "text": "It earns its keep on the wards.", "basis": "position", "basis_text": "my current view"}
    owed = next(s for s in brief["sections"] if s["id"] == "a-owed")
    assert owed["paras"] == [] and owed["gap"].startswith("I do not yet know") and owed["to_find_out"]

    md = started.get("/api/brief.md")
    assert md.headers["content-type"].startswith("text/markdown") and "attachment" in md.headers["content-disposition"]
    assert md.text.startswith("# Takeover brief\n\nFor Sam, my sponsor · 1 Feb 2027 · The rota tool for ward managers\n")
    assert "Hold it steady until September. *(told by Sam)*" in md.text
    assert "**Not known yet.** I do not yet know" in md.text


def test_brief_needs_a_starting_line(client):
    r = client.get("/api/brief")
    assert r.status_code == 409 and r.json()["error"]["code"] == "setup_needed"
    assert client.get("/api/brief.md").status_code == 409


def test_export_holds_everything_and_delete_needs_the_product_sentence(started, conn):
    started.put("/api/answers/A1.1", json={"text": "Hold."})
    started.put("/api/seats/ca-manager", json={"name": "Dana Okoro"})
    s = started.post("/api/sources", json={"title": "Steering notes", "text": NOTES}).json()
    statements.file(conn, s["id"], [{"quote": "we promised the wards the rota view by March", "kind": "commitment", "item_ids": ["A1.3"]}])
    started.put("/api/settings", json={"model": "claude-sonnet-5"})

    r = started.get("/api/export")
    assert "attachment" in r.headers["content-disposition"]
    data = json.loads(r.text)
    assert data["workspace"][0]["product"] == "The rota tool for ward managers"
    assert data["answers"][0]["text"] == "Hold." and data["answer_history"] and data["seats"][0]["name"] == "Dana Okoro"
    assert data["sources"][0]["text"] == NOTES and data["statements"][0]["quote"].startswith("we promised")
    assert data["statement_items"] and data["events"] and data["settings"] == [{"key": "model", "value": "claude-sonnet-5"}]

    wrong = started.request("DELETE", "/api/workspace", json={"product": "the rota tool"})
    assert wrong.status_code == 409 and "The rota tool for ward managers" in wrong.json()["error"]["message"]
    assert started.get("/api/answers").json()["answers"]

    assert started.request("DELETE", "/api/workspace", json={"product": "The rota tool for ward managers"}).json() == {"deleted": True, "scrubbed": True}
    after = json.loads(started.get("/api/export").text)
    for table in ("workspace", "answers", "answer_history", "seats", "sources", "source_chunks", "statements", "statement_items", "events", "settings"):
        assert after[table] == [], table
    assert conn.execute("SELECT COUNT(*) FROM search_index").fetchone()[0] == 0
    assert started.get("/api/workspace").json()["exists"] is False
    assert started.post("/api/sources", json={"text": "Fresh start"}).json()["id"] == s["id"] + 1  # an id is never used twice


def test_delete_with_no_product_sentence_needs_a_phrase(client):
    assert client.request("DELETE", "/api/workspace", json={"product": ""}).status_code == 409
    assert client.request("DELETE", "/api/workspace", json={"product": "delete everything"}).status_code == 200
