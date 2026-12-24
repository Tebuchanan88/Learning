from __future__ import annotations

from app import clock


def test_workspace_starts_empty_and_saves(client):
    assert client.get("/api/workspace").json()["exists"] is False
    r = client.put("/api/workspace", json={"route": "B", "product": "  A rota tool  ", "date": "2027-01-15"})
    ws = r.json()
    assert ws["exists"] and ws["route"] == "B" and ws["product"] == "A rota tool" and ws["created_at"]
    assert client.put("/api/workspace", json={"position": "I think we hold."}).json()["route"] == "B"
    assert client.put("/api/workspace", json={"date": "next week"}).status_code == 422


def test_content_is_served(client):
    body = client.get("/api/content").json()
    assert [r["id"] for r in body["routes"]] == ["A", "B"]


def test_answer_saves_fields_one_at_a_time(started):
    r = started.put("/api/answers/A1.1", json={"text": "Hold it steady until September."})
    assert r.json()["basis"] == "guess" and r.json()["waiting"] is False
    r = started.put("/api/answers/A1.1", json={"basis": "told", "source": "Sam"})
    a = r.json()
    assert a["text"] == "Hold it steady until September." and a["basis"] == "told" and a["source"] == "Sam"
    assert started.put("/api/answers/A1.2", json={"waiting": True, "waiting_on": "Dana"}).json()["waiting"] is True
    assert started.put("/api/answers/A1.1", json={"basis": "heard"}).status_code == 422
    assert {a["item_id"] for a in started.get("/api/answers").json()["answers"]} == {"A1.1", "A1.2"}


def test_history_collapses_edits_within_ten_minutes(started):
    for text in ("H", "Ho", "Hold it steady."):
        started.put("/api/answers/A1.1", json={"text": text})
        clock.advance(minutes=2)
    history = started.get("/api/answers/A1.1/history").json()["history"]
    assert [h["text"] for h in history] == ["Hold it steady."]

    clock.advance(minutes=30)
    started.put("/api/answers/A1.1", json={"text": "Grow it in the north."})
    clock.advance(minutes=1)
    started.put("/api/answers/A1.1", json={"basis": "told", "source": "Sam"})
    history = started.get("/api/answers/A1.1/history").json()["history"]
    assert [(h["text"], h["basis"], h["source"]) for h in history] == [
        ("Grow it in the north.", "told", "Sam"),
        ("Hold it steady.", "guess", ""),
    ]


def test_history_ignores_a_change_that_was_undone(started):
    started.put("/api/answers/A1.1", json={"text": "Hold it steady."})
    clock.advance(hours=1)
    started.put("/api/answers/A1.1", json={"text": "Hold it steady. Maybe."})
    clock.advance(minutes=1)
    started.put("/api/answers/A1.1", json={"text": "Hold it steady."})
    history = started.get("/api/answers/A1.1/history").json()["history"]
    assert [h["text"] for h in history] == ["Hold it steady."]


def test_history_is_not_written_for_flags_or_an_empty_answer(started):
    started.put("/api/answers/A1.1", json={"waiting": True})
    started.put("/api/answers/A1.1", json={"basis": "told"})
    assert started.get("/api/answers/A1.1/history").json()["history"] == []
    started.put("/api/answers/A1.1", json={"text": "Now I know."})
    clock.advance(hours=1)
    started.put("/api/answers/A1.1", json={"skipped": True})
    assert len(started.get("/api/answers/A1.1/history").json()["history"]) == 1


def test_seats(started):
    assert started.get("/api/seats").json() == {"seats": []}
    r = started.put("/api/seats/ca-manager", json={"name": "Dana Okoro", "asked": ["A1.1#3"]})
    assert r.json() == {"conv_id": "ca-manager", "name": "Dana Okoro", "notes": "", "asked": ["A1.1#3"], "request": "", "questions": ""}
    r = started.put("/api/seats/ca-manager", json={"notes": "Said: settle in."})
    assert r.json()["name"] == "Dana Okoro" and r.json()["asked"] == ["A1.1#3"]
    assert started.put("/api/seats/nobody", json={"name": "x"}).status_code == 404


def test_settings_model(make_client):
    c = make_client()
    s = c.get("/api/settings").json()
    assert s["model"] == "claude-opus-5-6" and s["model_source"] == "default"
    s = c.put("/api/settings", json={"model": "claude-sonnet-5"}).json()
    assert s["model"] == "claude-sonnet-5" and s["model_source"] == "setting"
    assert c.put("/api/settings", json={"model": "not a model!"}).status_code == 422
    assert c.put("/api/settings", json={"model": ""}).json()["model_source"] == "default"
