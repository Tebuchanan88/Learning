"""The sentences the app says about itself match what it does: whose a draft is, what a draft is
built from, and what the scripted consent lines promise about notes."""
from __future__ import annotations

import json
from pathlib import Path

from app import content

ROOT = Path(__file__).parent.parent
RULE = "A draft is Claude's until you adopt it. Adopting is your act: read each sentence against the line it cites and change the words first."


def _routes() -> dict:
    return json.loads((ROOT / "app/content/routes.json").read_text(encoding="utf-8"))


def _moves(item_id: str) -> list[dict]:
    return content.item(item_id)["moves"]


def test_the_draft_rule_is_one_sentence_and_does_not_claim_an_edit_is_required():
    form = _routes()["form"]
    js = (ROOT / "app/static/js/views/distill.js").read_text(encoding="utf-8")
    assert RULE.replace("'", "\\u2019") in js
    assert RULE in form["aiDoes"][-1] and RULE in form["aiNeverDoes"][1]
    assert any(RULE in m["text"] for m in _moves("A5.6"))
    # adopt() does not require an edit, so nothing may say a draft waits on one
    for path in ("app/content/routes.json", "app/static/js/views/distill.js", "README.md"):
        assert "edited and adopted" not in (ROOT / path).read_text(encoding="utf-8"), path


def test_the_words_say_drafts_use_filed_lines_not_only_kept_ones():
    # build_context sends lines with status new or kept, kept first
    text = (ROOT / "app/content/routes.json").read_text(encoding="utf-8")
    assert "the lines you kept" not in text
    for name in ("direction.js", "roadmap.js"):
        assert "lines kept from your library" not in (ROOT / "app/static/js/views" / name).read_text(encoding="utf-8"), name


def test_consent_lines_say_where_notes_go_and_do_not_promise_privacy():
    sent = "so the text is sent to that service and kept there for a time"
    for item_id in ("A3.1", "A4.2", "B2.1"):
        scripts = [m["text"] for m in _moves(item_id) if "AI tool" in m["text"]]
        assert scripts, item_id
        for script in scripts:
            assert sent in script and "privately" not in script and "brief" in script, item_id


def test_the_carry_on_is_prepared_before_the_call_and_ask_ticks_keep_their_place():
    moves = _moves("B6.3")
    prepare = next(i for i, m in enumerate(moves) if m["text"].startswith("Before the date"))
    call = next(i for i, m in enumerate(moves) if m["text"].startswith("On the date, make the call again"))
    assert prepare < call
    # ask ticks are keyed by item id and move index (people.js), so the asks stay where they were
    assert [i for i, m in enumerate(moves) if m["kind"] == "ask"] == [0, 3, 7, 8]


def test_no_em_dashes_in_the_route_content():
    assert "\u2014" not in (ROOT / "app/content/routes.json").read_text(encoding="utf-8")
