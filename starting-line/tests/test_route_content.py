"""The route content holds together: every ask has a seat that lists its item, earlier moves keep
their places, the method's later additions are there, and the words about the app name what it has."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
DATA = json.loads((ROOT / "app/content/routes.json").read_text(encoding="utf-8"))
ROUTES = {r["id"]: r for r in DATA["routes"]}
ITEMS = {i["id"]: (r, i) for r in DATA["routes"] for s in r["stages"] for i in s["items"]}

# The asks that existed before the later additions, as item id -> positions (people.js keys a tick
# by item id and position, so a stored tick must still point at the same ask).
EARLIER_ASKS = {
    "A1.1": [0, 1, 2, 3, 4], "A3.2": [1, 2], "A3.3": [0, 1, 2, 3], "A4.1": [1, 2, 3], "A4.2": [0, 2, 3],
    "A4.3": [0, 1, 2, 3], "A5.1": [2, 3, 4], "A5.2": [1], "B2.2": [0, 1, 2, 4], "B4.2": [0, 2],
    "B5.1": [2, 3], "B5.3": [0, 1, 2], "B5.4": [1, 2], "B6.3": [0, 3, 7, 8],
}


def _moves(item_id: str) -> list[dict]:
    return ITEMS[item_id][1]["moves"]


def _said(item_id: str, words: str, who: str | None = None) -> dict:
    found = [m for m in _moves(item_id) if words in m["text"] and (who is None or m["who"] == who)]
    assert found, (item_id, words, who)
    return found[0]


def test_every_ask_goes_to_a_seat_on_its_route_and_that_seat_lists_the_item():
    for item_id, (route, item) in ITEMS.items():
        seats = {c["who"]: c for c in route["conversations"]}
        for n, move in enumerate(item["moves"]):
            assert move["kind"] in ("ask", "look", "try", "decide"), (item_id, n)
            if move["kind"] != "ask":
                assert move["who"] == "", (item_id, n)
                continue
            assert move["who"] in seats, (item_id, n, move["who"])
            assert item_id in seats[move["who"]]["itemIds"], (item_id, n, move["who"])


def test_every_id_is_unique_and_every_reference_points_at_something():
    conv_ids = [c["id"] for r in DATA["routes"] for c in r["conversations"]]
    assert len(conv_ids) == len(set(conv_ids))
    assert len(ITEMS) == sum(len(s["items"]) for r in DATA["routes"] for s in r["stages"])
    for route in DATA["routes"]:
        own = {i["id"] for s in route["stages"] for i in s["items"]}
        sections = {s["id"] for s in route["brief"]["sections"]}
        whos = [c["who"] for c in route["conversations"]]
        assert len(whos) == len(set(whos))
        assert set(route["twoDayPath"]) <= own
        for s in route["stages"]:
            for item in s["items"]:
                assert item["feeds"] and set(item["feeds"]) <= sections, item["id"]
        for c in route["conversations"]:
            assert c["itemIds"] and set(c["itemIds"]) <= own and len(c["itemIds"]) == len(set(c["itemIds"])), c["id"]
            for item_id in c["itemIds"]:   # a seat lists an item only if the item asks that seat something
                assert any(m["kind"] == "ask" and m["who"] == c["who"] for m in _moves(item_id)), (c["id"], item_id)


def test_asks_that_were_there_before_keep_their_positions():
    for item_id, places in EARLIER_ASKS.items():
        asks = [n for n, m in enumerate(_moves(item_id)) if m["kind"] == "ask"]
        assert asks[: len(places)] == places, item_id


def test_the_later_method_additions_are_each_on_an_existing_item():
    premortem = "it is six months on and this has failed"
    assert _said("A5.2", premortem, "The person who has been deciding") and _said("B5.4", premortem, "The team and the sponsor, together")
    champion = "who with standing has argued for this in a room you were in"  # a past case, not a prediction about someone else
    assert _said("A5.2", champion, "Sponsor, playback") and _said("B5.1", champion, "Sponsor, the call")
    assert _said("A1.1", "How fast does this need to move?", "Sponsor") and _said("A1.1", "How do you want to hear from me", "Sponsor")
    assert _said("B5.1", "The size of the go follows what you have seen")["kind"] == "decide"
    assert _said("B5.1", "I am asking for a limit, not an estimate", "Sponsor, the call")
    assert _said("B6.2", "past the time limit your sponsor gave")["kind"] == "decide"
    assert _said("A5.1", "as a range and not a single figure", "The team, together") and "two or three different ways" in _said("A5.1", "as a range and not a single figure")["text"]
    assert "It is not a score" in _said("A5.1", "read the usage list you asked for on day one once more")["text"]
    assert _said("A3.3", "that recent buyer")["kind"] == "try"
    went_wrong = "what happened, and what did it cost you"  # does not presuppose that something went wrong
    assert _said("A5.1", went_wrong, "A person who uses it") and _said("B4.2", went_wrong, "A person with the problem")
    assert _said("A3.2", "who noticed", "A person who uses it") and _said("B2.2", "who noticed", "A person with the problem")
    assert "without being shown" in _moves("B4.1")[0]["text"] and "does no harm" in _moves("B4.1")[0]["text"]
    assert _said("B4.2", "hand over the sketch, name the task from their own story, and say nothing")
    assert _said("A4.3", "where does your work meet this product", "A working peer")
    assert _said("A4.1", "Which other teams does this team wait on", "The team, together")
    assert _said("B5.3", "what this replaces and why it is better", "A first user")
    assert _said("A3.3", "What did we have that they could not match?", "Sales or account managers (market product)")
    assert _said("B6.3", "those who would be stuck without it")["kind"] == "decide"
    assert _said("A4.2", "about the technology or about how things are done here", "Each team member, one to one")
    assert _said("B6.3", "write one sentence of longer aim") and _said("A5.6", "Write one sentence of longer aim")
    assert "prefer one your sponsor would recognise" in _moves("A4.5")[3]["text"] and "Tell your sponsor the same day" in _moves("A4.5")[4]["text"]
    assert _said("A4.2", "raised the same decision that has been stuck")["kind"] == "decide"
    assert _said("B2.4", "were these the wrong people?")["kind"] == "look"


def test_the_holding_line_takes_its_date_from_the_sponsor_not_from_a_fixed_four_weeks():
    first = _moves("A1.3")[0]["text"]
    assert "'Until [date] I am here to understand" in first and "For the next four weeks" not in first
    assert "the one your sponsor gave when you asked how fast this needs to move" in first


def test_the_carry_on_asks_do_not_read_as_coming_before_a_call_already_made():
    moves = _moves("B6.3")
    assert not any(m["text"].startswith("Before the carry-on call") for m in moves)
    assert all(moves[n]["text"].startswith("For 'who is next', in the weeks before the date") for n in (7, 8))
    assert "Two asks further down this card feed it" in moves[5]["text"]


def test_leave_these_for_now_says_when_the_direction_falls_due():
    line = next(x for x in ROUTES["A"]["ignoreAtFirst"] if "vision or strategy" in x)
    assert "in your first month" in line and "about day 60" in line and "about day 90" in line


def test_the_words_about_the_app_name_only_what_it_has():
    text = (ROOT / "app/content/routes.json").read_text(encoding="utf-8")
    for gone in ("People and records", "Told versus found", "contributor link", "viewer link", "share by link", "does not exist here"):
        assert gone not in text, gone
    tabs = dict(re.findall(r'\["(\w+)", "(\w+)"\]', (ROOT / "app/static/js/app.js").read_text(encoding="utf-8")))
    screens = [s["name"] for s in DATA["form"]["screens"]]
    assert len(screens) == len(set(screens))
    for key, label in tabs.items():
        assert label in screens, label
    # the screens that are not tabs are parts of one: each names where it is reached from
    part_of = {"Start": "Change setup", "Move card": "", "A person's page": "", "Debrief": "person's page", "Told and found": "Reached from the Brief"}
    assert set(screens) - set(tabs.values()) == set(part_of)
    for name, where in part_of.items():
        assert where in next(s["does"] for s in DATA["form"]["screens"] if s["name"] == name), name
    views = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "app/static/js/views").glob("*.js"))
    for words in ("Check my questions", "Question my answer", "Told and found", "Your own decisions", "What must be true", "In the room", "Ask for their time", "Who could settle this?", "Your own questions"):
        assert words in views and words in text, words


@pytest.mark.parametrize("route_id", ["A", "B"])
def test_if_there_is_time_marks_only_asks_a_pressed_pm_can_leave(route_id):
    marked = [(i, m) for i, (r, item) in ITEMS.items() if r["id"] == route_id for m in item["moves"] if "f there is time" in m["text"]]
    if route_id == "B":
        assert not marked
        return
    assert sorted({i for i, _ in marked}) == ["A3.3", "A4.3", "A5.1"]
    never_optional = set(re.findall(r"A\d\.\d", "A1.1 A1.3 A2.1 A3.2 A3.4 A5.2"))
    assert not never_optional & {i for i, _ in marked}
