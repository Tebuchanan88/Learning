"""The two routes: product content, loaded once. Ids are stable."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).parent / "content" / "routes.json"


@lru_cache(maxsize=1)
def load() -> dict:
    return json.loads(PATH.read_text(encoding="utf-8"))


def route(route_id: str) -> dict | None:
    return next((r for r in load()["routes"] if r["id"] == route_id), None)


def items(route_id: str) -> list[dict]:
    """Every item of a route in route order, each with its stage attached as 'stage'."""
    r = route(route_id)
    if not r:
        return []
    return [{**item, "stage": {k: s[k] for k in ("id", "name", "when")}} for s in r["stages"] for item in s["items"]]


def ordered_items(route_id: str) -> list[dict]:
    """The first-two-days path first, then the rest in route order."""
    r = route(route_id)
    if not r:
        return []
    all_items = items(route_id)
    by_id = {i["id"]: i for i in all_items}
    first = [by_id[i] for i in r.get("twoDayPath", []) if i in by_id]
    seen = {i["id"] for i in first}
    return first + [i for i in all_items if i["id"] not in seen]


@lru_cache(maxsize=1)
def _all_items() -> dict[str, dict]:
    return {i["id"]: i for r in load()["routes"] for i in items(r["id"])}


def item(item_id: str) -> dict | None:
    return _all_items().get(item_id)


def item_ids(route_id: str | None = None) -> set[str]:
    """Valid item ids: of one route, or of both when no route is given."""
    if route_id:
        return {i["id"] for i in items(route_id)}
    return set(_all_items())


def question(item_id: str) -> str:
    found = item(item_id)
    return found["question"] if found else item_id


def conversation(conv_id: str) -> dict | None:
    for r in load()["routes"]:
        for c in r["conversations"]:
            if c["id"] == conv_id:
                return c
    return None


def question_list(route_id: str) -> list[dict]:
    """[{id, question}] for a route: the stable prefix the Claude layer caches."""
    return [{"id": i["id"], "question": i["question"]} for i in items(route_id)]
