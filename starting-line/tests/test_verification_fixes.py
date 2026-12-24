"""Defects found when the app was driven end to end, each pinned here."""
from __future__ import annotations

from app import clock
from app.ai import jobs, reading, schemas
from app.store import statements

from .test_ai_flows import Scripted


def _source(client, title: str, lines: list[str]) -> dict:
    r = client.post("/api/sources", json={"title": title, "kind": "meeting", "text": "\n\n".join(lines)})
    assert r.status_code == 201, r.text
    return r.json()


def test_capped_conflict_check_compares_the_source_just_read(started, conn, monkeypatch):
    """With more passages on a question than can be compared at once, the lines from the
    source that was just read are the reason for the check, so they are not the ones left out."""
    monkeypatch.setattr(jobs, "MAX_CONFLICT_STATEMENTS", 3)
    old_lines = [f"The older note number {i} says the rota tool is held steady." for i in range(5)]
    old = _source(started, "Old notes", old_lines)
    statements.file(conn, old["id"], [{"quote": q, "kind": "fact", "item_ids": ["A1.1"]} for q in old_lines])

    new_line = "The newest note says the rota tool is to be run down this year."
    new = _source(started, "New notes", [new_line])
    scripted = Scripted(
        read=schemas.ReadOut(statements=[schemas.FoundStatement(quote=new_line, kind="fact", speaker="", when_text="", item_ids=["A1.1"])], mentions=[]),
        conflicts=schemas.ConflictOut(pairs=[]),
    )
    started.app.state.llm = scripted
    assert started.post(f"/api/sources/{new['id']}/read", json={}).status_code == 202
    reading.wait()

    check = next(c for c in scripted.calls if c.job == "conflicts")
    assert new_line in [s["quote"] for s in check.payload["statements"]]
    assert len(check.payload["statements"]) == 3

    # The check ran; it was capped. The note and the home screen say that, not that it failed.
    full = started.get(f"/api/sources/{new['id']}").json()
    assert full["status"] == "read" and "A1.1 (3 passages left out)" in full["check_note"]
    started.post("/api/workspace/seen")
    events = [e["summary"] for e in conn.execute("SELECT summary FROM events WHERE kind = 'conflict_check_failed'")]
    assert events and all("did not cover everything" in e and "did not finish" not in e for e in events)


def test_a_request_with_a_due_date_shows_on_today(started, conn):
    text = "Dana asked for the support numbers before the steering group meets."
    s = _source(started, "Email from Dana", [text])
    filed = statements.file(conn, s["id"], [{"quote": text, "kind": "request", "item_ids": []}])
    assert filed["added"]
    sid = started.get("/api/statements?kind=request").json()["statements"][0]["id"]
    assert started.patch(f"/api/statements/{sid}", json={"due_on": clock.today().isoformat()}).status_code == 200
    due = [a for a in started.get("/api/today").json()["attention"] if a["kind"] == "request_due"]
    assert len(due) == 1 and due[0]["sentence"].startswith("A request is due today:")
