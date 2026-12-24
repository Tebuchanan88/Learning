"""The roadmap is fed by the adopted direction, each item's kind is worked out by the server from
what it cites, and on route B the Roadmap screen says there is nothing to schedule until the call."""
from __future__ import annotations

from app import clock, content
from app.ai import distill, schemas

from .test_ai_flows import Scripted, read
from .test_sources import add


def _adopt_a_direction(client) -> dict:
    client.put("/api/answers/A1.1", json={"text": "Held steady until the budget round.", "basis": "told", "source": "Sam"})
    d = client.post("/api/distill/direction").json()
    return client.post(f"/api/distillations/{d['id']}/adopt").json()


def _item(title: str, kind: str, *refs: str) -> schemas.RoadmapItem:
    return schemas.RoadmapItem(kind=kind, title=title, for_whom="", outcome="It is done.",
                               why=[schemas.Line(text="This is the reason on record.", refs=list(refs))], open_questions=[])


def _all(d: dict) -> dict:
    return {i["title"]: i for h in ("now", "next", "later") for i in d["content"]["horizons"][h]}


def test_a_roadmap_cites_the_adopted_direction_and_the_server_decides_each_kind(started):
    full = read(started, add(started)["id"])
    promise = next(s["id"] for s in full["statements"] if s["kind"] == "commitment")
    other = next(s["id"] for s in full["statements"] if s["kind"] != "commitment")
    direction = _adopt_a_direction(started)
    first = f"d{direction['id']}.1"
    started.app.state.llm = model = Scripted(roadmap=schemas.RoadmapOut(
        now=[_item("Keep the promise", "follows_direction", f"s{promise}"),          # called a choice; it cites only a promise
             _item("Promised and chosen", "inherited_obligation", first, f"s{promise}")],
        next=[_item("Carry out the direction", "inherited_obligation", first),       # called inherited; it cites the direction
              _item("Something on record", "follows_direction", f"s{other}"),        # cites neither
              _item("A sentence that is not there", "follows_direction", f"d{direction['id']}.999"),
              _item("A direction that is not there", "follows_direction", "d31337.1")],
        later=[]))
    r = started.post("/api/distill/roadmap")
    assert r.status_code == 201, r.text
    d = r.json()
    # the adopted direction went to the model as citable entries
    call = model.calls[-1]
    assert f"[{first}]" in call.user and "The direction the product manager adopted (version 1)" in call.user
    sent = [e for e in call.payload["entries"] if e["type"] == "direction"]
    assert sent and sent[0]["ref"] == first and sent[0]["text"] == direction["content"]["sections"]["value"][0]["text"]
    # a citation of a sentence that was not sent is checked like any other: the item is removed and counted
    items = _all(d)
    assert set(items) == {"Keep the promise", "Promised and chosen", "Carry out the direction", "Something on record"}
    assert d["removed_count"] == 4  # two uncited reasons and the two items they left with none
    # the kind comes from the citations, not from what the model called the item
    assert items["Keep the promise"]["kind"] == "inherited"
    assert items["Carry out the direction"]["kind"] == "follows"
    assert items["Something on record"]["kind"] == "untied"
    assert items["Promised and chosen"]["kind"] == "inherited"  # cites both: the one case the model's word settles
    cited = items["Carry out the direction"]["why"][0]["cited"][0]
    assert cited["type"] == "direction" and cited["version"] == 1 and cited["text"] == sent[0]["text"] and cited["link"] == f"#direction/{direction['id']}"
    assert items["Carry out the direction"]["rests_on"] == ["direction"]
    assert d["content"]["from_direction"]["version"] == 1 and d["content"]["from_direction"]["newer"] is None
    assert "The direction you adopted (version 1) was sent too" in d["context_note"]

    # the PM's edit keeps a real citation of the direction, loses an invented one, and may move an item to the other kind
    body = d["content"]
    chosen = next(i for i in body["horizons"]["next"] if i["title"] == "Carry out the direction")
    chosen["why"][0]["refs"] = [first, "d31337.1", f"d{direction['id']}.999"]
    chosen["kind_mine"] = "inherited"
    edited = _all(started.put(f"/api/distillations/{d['id']}", json={"content": body}).json())
    assert edited["Carry out the direction"]["why"][0]["refs"] == [first]
    assert edited["Carry out the direction"]["kind"] == "inherited" and edited["Carry out the direction"]["kind_worked"] == "follows"
    assert edited["Keep the promise"]["kind"] == "inherited" and edited["Keep the promise"]["kind_mine"] == ""
    again = started.get(f"/api/distillations/{d['id']}").json()
    assert again["content"]["from_direction"]["version"] == 1  # an edit does not lose which direction it was drafted with

    # a direction adopted later is said on the roadmap that was drafted with the earlier one
    clock.advance(hours=1)
    started.app.state.llm = None
    newer = _adopt_a_direction(started)
    assert started.get(f"/api/distillations/{d['id']}").json()["content"]["from_direction"]["newer"]["version"] == newer["version"]
    # only the roadmap may cite a direction: a direction line cannot
    draft = started.post("/api/distill/direction").json()
    draft["content"]["sections"]["value"].append({"text": "My own line.", "refs": [first]})
    saved = started.put(f"/api/distillations/{draft['id']}", json={"content": draft["content"]}).json()
    assert saved["content"]["sections"]["value"][-1]["refs"] == []


def test_with_no_adopted_direction_a_roadmap_is_still_drafted_and_says_so(started):
    full = read(started, add(started)["id"])
    promise = next(s["id"] for s in full["statements"] if s["kind"] == "commitment")
    standing = started.get("/api/distillations?kind=roadmap").json()["standing"]
    assert standing == {"direction": None, "before_call": None}
    # a direction that was drafted but not adopted is not a position and is not sent
    started.put("/api/answers/A1.1", json={"text": "Held steady until the budget round.", "basis": "told", "source": "Sam"})
    unadopted = started.post("/api/distill/direction").json()
    started.app.state.llm = model = Scripted(roadmap=schemas.RoadmapOut(
        now=[_item("Keep the promise", "follows_direction", f"s{promise}")],
        next=[_item("Carry out the draft", "follows_direction", f"d{unadopted['id']}.1"),
              _item("What you wrote", "follows_direction", "a:A1.1")],
        later=[]))
    r = started.post("/api/distill/roadmap")
    assert r.status_code == 201, r.text
    d = r.json()
    call = model.calls[-1]
    assert "has not adopted a direction yet" in call.user and not [e for e in call.payload["entries"] if e["type"] == "direction"]
    assert d["content"]["from_direction"] is None and "You have not adopted a direction, so none was sent." in d["context_note"]
    items = _all(d)
    assert set(items) == {"Keep the promise", "What you wrote"} and d["removed_count"] == 2
    # every item that is not an inherited obligation is tied to no direction, whatever the model called it
    assert items["Keep the promise"]["kind"] == "inherited" and items["What you wrote"]["kind"] == "untied"
    # and the PM cannot place an item under a direction that was never adopted
    body = d["content"]
    body["horizons"]["next"][0]["kind_mine"] = "follows"
    body["horizons"]["now"][0]["kind_mine"] = "untied"
    edited = _all(started.put(f"/api/distillations/{d['id']}", json={"content": body}).json())
    assert edited["What you wrote"]["kind"] == "untied" and edited["Keep the promise"]["kind"] == "untied"
    # a direction adopted afterwards does not reach back: this roadmap was drafted with none,
    # so nothing in it follows from one, and the page's sentence about it stays true
    started.post(f"/api/distillations/{unadopted['id']}/adopt")
    after = started.get(f"/api/distillations/{d['id']}").json()
    assert after["content"]["from_direction"] is None
    assert _all(after)["What you wrote"]["kind"] == "untied" and _all(after)["What you wrote"]["kind_mine"] == ""
    body["horizons"]["next"][0]["why"][0]["refs"] = [f"d{unadopted['id']}.1"]  # nor by citing it after the fact
    again = _all(started.put(f"/api/distillations/{d['id']}", json={"content": body}).json())
    assert again["What you wrote"]["kind"] == "untied" and again["What you wrote"]["kind_worked"] == "untied"
    assert started.get("/api/distillations?kind=roadmap").json()["standing"]["direction"]["version"] == 1
    # a roadmap drafted now is given it, and there the PM's placing stands
    started.app.state.llm = Scripted(roadmap=schemas.RoadmapOut(now=[], next=[_item("What you wrote", "follows_direction", "a:A1.1")], later=[]))
    fresh = started.post("/api/distill/roadmap").json()
    assert fresh["content"]["from_direction"]["id"] == unadopted["id"] and _all(fresh)["What you wrote"]["kind"] == "untied"
    body = fresh["content"]
    body["horizons"]["next"][0]["kind_mine"] = "follows"
    assert _all(started.put(f"/api/distillations/{fresh['id']}", json={"content": body}).json())["What you wrote"]["kind"] == "follows"


def test_an_adopted_roadmap_keeps_each_item_in_its_group_when_a_passage_is_removed(started):
    source = add(started)
    full = read(started, source["id"])
    promise = next(s["id"] for s in full["statements"] if s["kind"] == "commitment")
    adopted = _adopt_a_direction(started)
    ref = f"d{adopted['id']}.1"
    started.app.state.llm = Scripted(roadmap=schemas.RoadmapOut(
        now=[_item("Keep the promise", "inherited_obligation", f"s{promise}")],
        next=[_item("Both said inherited", "inherited_obligation", ref, f"s{promise}")], later=[]))
    d = started.post("/api/distill/roadmap").json()
    assert {t: i["kind"] for t, i in _all(d).items()} == {"Keep the promise": "inherited", "Both said inherited": "inherited"}
    # a draft is worked out live: it is not a record yet
    assert "kind_adopted" not in _all(d)["Keep the promise"]
    record = started.post(f"/api/distillations/{d['id']}/adopt").json()
    assert all(i["kind_adopted"] == "inherited" for i in _all(record).values())
    assert started.delete(f"/api/sources/{source['id']}").status_code in (200, 204)
    after = _all(started.get(f"/api/distillations/{d['id']}").json())
    # the passage shows as removed, and the items stay where they were adopted
    assert after["Keep the promise"]["why"][0]["cited"][0]["type"] == "removed"
    assert after["Keep the promise"]["kind"] == "inherited" and after["Both said inherited"]["kind"] == "inherited"


def test_the_stand_in_exercises_both_kinds(started):
    read(started, add(started)["id"])
    _adopt_a_direction(started)
    d = started.post("/api/distill/roadmap").json()
    kinds = {i["kind"] for i in _all(d).values()}
    assert {"follows", "inherited"} <= kinds
    assert all(i["kind"] == "inherited" for i in d["content"]["horizons"]["now"])


def test_a_roadmap_stored_before_kinds_existed_still_reads(started, conn):
    full = read(started, add(started)["id"])
    promise = next(s["id"] for s in full["statements"] if s["kind"] == "commitment")
    old = {"horizons": {"now": [{"id": "r1", "title": "Ship the rota view", "for_whom": "", "outcome": "", "origin": "drafted", "open_questions": [],
                                 "why": [{"text": "It was promised.", "refs": [f"s{promise}"]}]}],
                        "next": [{"id": "m1", "title": "My own item", "for_whom": "", "outcome": "", "origin": "mine", "open_questions": [], "why": []}], "later": []}}
    from app.store import distillations
    row = distillations.create(conn, "roadmap", old)
    d = started.get(f"/api/distillations/{row['id']}").json()
    assert d["content"]["from_direction"] is None
    assert d["content"]["horizons"]["now"][0]["kind"] == "inherited" and d["content"]["horizons"]["next"][0]["kind"] == "untied"


def test_on_route_b_the_roadmap_waits_for_the_call_but_is_not_locked(client):
    item_id = distill.GO_CALL["B"]
    assert content.item(item_id) and item_id in content.item_ids("B")  # the move the note links to exists on route B
    client.put("/api/workspace", json={"route": "B", "product": "A booking service for small clinics", "audience": "Sam, my sponsor", "date": "2027-02-01"})
    read(client, add(client)["id"])
    standing = client.get("/api/distillations?kind=roadmap").json()["standing"]
    assert standing["before_call"] == {"item_id": item_id, "question": content.question(item_id), "link": f"#move/{item_id}"}
    # drafting is still possible, and the model is told to keep to the first version
    empty = schemas.RoadmapOut(now=[], next=[], later=[])
    client.app.state.llm = model = Scripted(roadmap=empty)
    d = client.post("/api/distill/roadmap")
    assert d.status_code == 201, d.text
    assert "Limit this roadmap to the first version" in model.calls[-1].user and item_id in model.calls[-1].user
    assert "before the go, change or stop call was made" in d.json()["context_note"]
    # an answer that is only set aside, or empty, is not the call
    client.put(f"/api/answers/{item_id}", json={"text": "  ", "skipped": True})
    assert client.get("/api/distillations?kind=roadmap").json()["standing"]["before_call"] is not None
    # nor is one that has words and was then set aside: the route shows that move as set aside
    client.put(f"/api/answers/{item_id}", json={"text": "Go."})
    client.put(f"/api/answers/{item_id}", json={"skipped": True})
    assert client.get("/api/distillations?kind=roadmap").json()["standing"]["before_call"] is not None
    client.post("/api/distill/roadmap")
    assert "Limit this roadmap to the first version" in model.calls[-1].user
    client.put(f"/api/answers/{item_id}", json={"skipped": False})
    # once the call has an answer the note goes, and a draft is no longer limited
    client.put(f"/api/answers/{item_id}", json={"text": "Go, for clinics without a receptionist only.", "basis": "seen", "source": "three signed trials"})
    assert client.get("/api/distillations?kind=roadmap").json()["standing"]["before_call"] is None
    after = client.post("/api/distill/roadmap").json()
    assert "Limit this roadmap" not in model.calls[-1].user and "go, change or stop" not in after["context_note"]


def test_route_a_has_no_such_note(started):
    read(started, add(started)["id"])
    started.app.state.llm = model = Scripted(roadmap=schemas.RoadmapOut(now=[], next=[], later=[]))
    d = started.post("/api/distill/roadmap").json()
    assert started.get("/api/distillations?kind=roadmap").json()["standing"]["before_call"] is None
    assert "first version" not in model.calls[-1].user and "go, change or stop" not in d["context_note"]
