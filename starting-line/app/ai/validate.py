"""Checks on what the model returned. Pure functions: material in, what
survives and how many were thrown away out. Nothing here trusts the model.

Quote and reference checks themselves are in app/grounding.py; statements
from a source are checked where they are filed (store/statements.file).
"""
from __future__ import annotations

import re

from ..grounding import DIRECTION_SECTIONS, MIN_QUOTE_CHARS, SourceText, keep_cited, locate_quote, parse_ref
from ..store import debriefs

MAX_QUESTIONS = 3
MAX_GAPS = 6
HORIZONS = ("now", "next", "later")
SECTIONS = DIRECTION_SECTIONS
# A roadmap item follows from the adopted direction, is an obligation inherited with the product,
# or is not yet tied to a direction.
ITEM_KINDS = ("follows", "inherited", "untied")
_SAID = {"follows_direction": "follows", "inherited_obligation": "inherited", "follows": "follows", "inherited": "inherited"}


def item_kind(cites_direction: bool, cited_kinds: list[str], said: str = "") -> str:
    """Which kind a roadmap item is, from what its reasons cite. `cited_kinds` holds, for each
    statement cited, its kind ("commitment", "fact", ...). `said` is what the model called the
    item, and settles one case only: an item that cites both a sentence of the direction and
    a commitment. Otherwise the citations decide and the model's word counts for nothing:
    it cites the direction, so it follows from it; it cites a commitment already made and
    not the direction, so it is inherited; it cites neither, so it is tied to no direction."""
    promised = "commitment" in cited_kinds
    if cites_direction:
        return "inherited" if promised and said == "inherited" else "follows"
    return "inherited" if promised else "untied"


def cites_direction(refs) -> bool:
    return any((parse_ref(r) or ("",))[0] == "direction" for r in refs or [])


def _dicts(value) -> list[dict]:
    out = []
    for v in value or []:
        if hasattr(v, "model_dump"):
            v = v.model_dump()
        if isinstance(v, dict):
            out.append(v)
    return out


_NUMBER_WORDS = {
    "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "eleven": "11", "twelve": "12", "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50", "sixty": "60",
    "seventy": "70", "eighty": "80", "ninety": "90", "hundred": "100", "thousand": "1000", "million": "1000000",
}
_WORD = re.compile(r"[^\W\d_][\w\u2019'-]*")
_OPENERS = " \"'\u201c\u2018(["
_OWN_WORDS = {"I", "I'm", "I'll", "I've", "I'd", "I\u2019m", "I\u2019ll", "I\u2019ve", "I\u2019d"}


def _plain(word: str) -> str:
    word = word.lower().replace("\u2019", "'")
    return word[:-2] if word.endswith("'s") else word.strip("'-")


def _numbers_ok(text: str, supporting: str) -> bool:
    """True if every number written in `text`, in figures or in words, is also written in the
    material it cites. ("one" is left alone: it is rarely a count.)"""
    known = set(re.findall(r"\d+", supporting or ""))
    if not all(n in known for n in re.findall(r"\d+", text or "")):
        return False
    words = {_plain(w) for w in _WORD.findall(supporting or "")}
    return all(w not in _NUMBER_WORDS or w in words or _NUMBER_WORDS[w] in known for w in (_plain(x) for x in _WORD.findall(text or "")))


def _names_ok(text: str, supporting: str) -> bool:
    """True if every capitalised word in `text` is written in the material it cites. That is how
    a name of a person, a customer or a product shows itself, and Claude may not supply one.
    The first word of a sentence, and a word after a colon, is capitalised whatever it is and
    is not judged: a verb there ("Fix the offline mode") cannot be told from a name. So one
    invented first name at the very start of a sentence is not caught here; the interface
    shows the cited passage under each drafted line so that it can be seen."""
    words = {_plain(w) for w in _WORD.findall(supporting or "")}
    for match in _WORD.finditer(text or ""):
        word = match.group(0)
        if not word[0].isupper() or word in _OWN_WORDS:
            continue
        before = text[:match.start()].rstrip(_OPENERS)
        if not before or before[-1] in ".!?:;":
            continue
        if _plain(word) not in words:
            return False
    return True


def grounded(text: str, supporting: str) -> bool:
    """A drafted sentence may carry no number and no name that is not in what it cites."""
    return _numbers_ok(text, supporting) and _names_ok(text, supporting)


def _count(value) -> int:
    return len(list(value or []))


def conflict_pairs(pairs, statement_ids: set[int], has_answer: bool) -> tuple[list[tuple[int, int | None]], int]:
    """Pairs of ids that were both in the supplied context. Returns
    ([(statement id, other statement id or None for the PM's answer)], dropped)."""
    def side(raw):
        raw = (raw or "").strip().strip("[]") if isinstance(raw, str) else ""
        if raw.lower() == "answer":
            return "answer" if has_answer else None
        match = re.fullmatch(r"s?(\d{1,12})", raw)
        return int(match.group(1)) if match and int(match.group(1)) in statement_ids else None

    kept, seen = [], set()
    for pair in _dicts(pairs):
        a, b = side(pair.get("a")), side(pair.get("b"))
        if a is None or b is None or a == b:
            continue
        if a == "answer":
            a, b = b, a
        key = (a, None) if b == "answer" else tuple(sorted((a, b)))
        if key not in seen:
            seen.add(key)
            kept.append(key)
    return kept, _count(pairs) - len(kept)


def answer_questions(questions, answer_text: str) -> tuple[list[dict], int]:
    """Questions whose quoted phrase is in the PM's answer. At most three."""
    text = SourceText(answer_text or "")
    kept = []
    for q in _dicts(questions):
        question = " ".join((q.get("question") or "").split())
        span = text.locate(q.get("quoted") or "", min_chars=3)
        if question and span and len(kept) < MAX_QUESTIONS:
            kept.append({"question": question, "quoted": answer_text[span[0]:span[1]], "start": span[0], "end": span[1]})
    return kept, _count(questions) - len(kept)


QUESTION_PROBLEMS = ("leading", "hypothetical", "future", "opinion")


def question_lines(text: str) -> list[dict]:
    """The PM's own questions, one to a line: [{text, start, end}] with offsets into `text`.
    A leading bullet or number stays outside the span."""
    out, at = [], 0
    for line in (text or "").split("\n"):
        lead = re.match(r"\s*(?:[-*\u2022\u2013]\s+|\(?\d{1,2}[.)]\s+)?", line).end()
        body = line[lead:].rstrip()
        if body:
            out.append({"text": body, "start": at + lead, "end": at + lead + len(body)})
        at += len(line) + 1
    return out


def question_comments(comments, text: str, also: str = "") -> tuple[list[dict], int, int]:
    """Comments on the PM's own questions that quote them exactly. Returns (questions, dropped,
    rewordings left off): every question with the comments kept on it.

    A comment is dropped, and counted, when its quote is not in the PM's text character for
    character (whitespace aside), when the quote runs across two questions, when the problem is
    not one of the four known, or when the same problem is already noted on that question. A
    quote that is a whole question belongs to that question. A quote of part of one must be at
    least MIN_QUOTE_CHARS long and occur in exactly one question: words that two questions
    share do not say which is meant, so such a comment is dropped and counted, never attached
    to the first place the words occur. A
    suggested rewording is kept only as a question (it ends with a question mark) that carries
    no number and no name that is not in the PM's own questions; otherwise the comment stays and
    the rewording is left off, and that is counted too.
    """
    lines = question_lines(text)
    source = SourceText(text or "")
    for line in lines:
        line["comments"] = []
    kept, left_off = 0, 0
    for c in _dicts(comments):
        problem = c.get("problem")
        needle = " ".join((c.get("quoted") or "").split())
        whole = [l for l in lines if " ".join(l["text"].split()) == needle]
        if whole:  # the same question written twice: the first that does not carry this problem yet
            line = next((l for l in whole if not any(x["problem"] == problem for x in l["comments"])), whole[0])
        else:
            holding = [l for l in lines if needle in " ".join(l["text"].split())] if len(needle) >= MIN_QUOTE_CHARS else []
            line = holding[0] if len(holding) == 1 else None
        span = source.locate(needle, within=(line["start"], line["end"]), min_chars=3) if line and needle else None
        if span is None or not (line["start"] <= span[0] and span[1] <= line["end"]) or problem not in QUESTION_PROBLEMS \
                or any(x["problem"] == problem for x in line["comments"]):
            continue
        reworded = " ".join((c.get("reworded") or "").split())
        if reworded and not (reworded.endswith("?") and grounded(reworded, text + " " + also)):
            reworded, left_off = "", left_off + 1
        line["comments"].append({"problem": problem, "quoted": text[span[0]:span[1]], "start": span[0], "end": span[1], "reworded": reworded})
        kept += 1
    return lines, _count(comments) - kept, left_off


def request_sentences(sentences, supplied: str) -> tuple[list[str], int]:
    """At most three sentences, none carrying a number that was not supplied."""
    known = set(re.findall(r"\d+", supplied or ""))
    kept = []
    for s in sentences or []:
        s = " ".join(s.split()) if isinstance(s, str) else ""
        if s and len(kept) < 3 and all(n in known for n in re.findall(r"\d+", s)):
            kept.append(s)
    return kept, _count(sentences) - len(kept)


def ask_lines(lines, texts: dict[str, str], chunks: dict[str, dict], support: dict[str, str] | None = None, also: str = "") -> tuple[list[dict], int]:
    """Lines of an answer that rest on something that was supplied.

    `texts` maps each statement and answer reference in the context to its text.
    `chunks` maps a chunk id ("c7") to {source_id, source_title, start, text}.
    A chunk only counts through a quote found in that chunk's text, so a line
    is kept if it has a valid reference or a verified quote, and every number
    and every name in it is written in what it cites. `support` maps a
    reference to everything that was supplied with it (the passage and where
    it is from); `also` is other supplied text a line may draw a name from
    (the question). Returns (lines, removed); each line is
    {text, refs, quotes: [{source_id, source_title, quote, start, end}]}.
    """
    support = support or texts
    kept = []
    for line in _dicts(lines):
        quotes = []
        for q in _dicts(line.get("quotes")):
            chunk = chunks.get((q.get("ref") or "").strip().strip("[]")) if isinstance(q.get("ref"), str) else None
            span = locate_quote(chunk["text"], q.get("quote") or "") if chunk else None
            if span and not debriefs.touches(span, chunk.get("off_limits") or []):
                quotes.append({"source_id": chunk["source_id"], "source_title": chunk["source_title"],
                               "quote": chunk["text"][span[0]:span[1]], "start": chunk["start"] + span[0], "end": chunk["start"] + span[1]})
        cited, _ = keep_cited([{"text": line.get("text"), "refs": _refs(line)}], set(texts))
        refs = cited[0]["refs"] if cited else []
        text = " ".join((line.get("text") or "").split())
        supporting = " ".join([support[r] for r in refs] + [q["quote"] + " " + q["source_title"] for q in quotes] + [also])
        if text and (refs or quotes) and grounded(text, supporting):
            kept.append({"text": text, "refs": refs, "quotes": quotes})
    return kept, _count(lines) - len(kept)


def _refs(line: dict) -> list[str]:
    return [r.strip().strip("[]") for r in line.get("refs") or [] if isinstance(r, str)]


def _cited(lines, texts: dict[str, str], also: str = "") -> tuple[list[dict], int]:
    """Lines that cite a supplied reference and carry no number and no name their references do not."""
    cleaned = [{"text": " ".join((l.get("text") or "").split()), "refs": _refs(l)} for l in _dicts(lines)]
    kept, _ = keep_cited(cleaned, set(texts))
    kept = [l for l in kept if grounded(l["text"], " ".join([texts[r] for r in l["refs"]] + [also]))]
    return kept, _count(lines) - len(kept)


def direction(out, texts: dict[str, str], item_ids: set[str], also: str = "") -> tuple[dict, int]:
    """A direction draft with every uncited line and every off-route gap removed.
    `texts` maps each reference that was in the context to what was supplied with it;
    `also` is other supplied text a line may draw a name from (the product sentence)."""
    data = out.model_dump() if hasattr(out, "model_dump") else dict(out or {})
    sections, removed = {}, 0
    for name in SECTIONS:
        kept, gone = _cited(data.get(name), texts, also)
        sections[name] = [{**line, "origin": "drafted"} for line in kept]
        removed += gone
    gaps, seen = [], set()
    for gap in _dicts(data.get("gaps")):
        text, item_id = " ".join((gap.get("text") or "").split()), gap.get("item_id")
        if text and item_id in item_ids and item_id not in seen and len(gaps) < MAX_GAPS and grounded(text, also):
            seen.add(item_id)
            gaps.append({"text": text, "item_id": item_id})
    removed += _count(data.get("gaps")) - len(gaps)
    return {"sections": sections, "gaps": gaps}, removed


def roadmap(out, texts: dict[str, str], item_ids: set[str], also: str = "") -> tuple[dict, int, int]:
    """A roadmap draft. Returns (content, removed, blanked).

    An item needs a title and at least one cited reason; uncited reasons and
    items left with none are removed and counted. Its title and outcome may
    carry no number and no name its reasons' references do not. "For whom" is kept only
    if those words are written in what the item cites; otherwise it is left
    empty for the PM to fill, and counted in `blanked`. `said` keeps what the
    model called the item (follows or inherited); which kind it is shown as is
    worked out from its citations when it is read out (item_kind).
    """
    data = out.model_dump() if hasattr(out, "model_dump") else dict(out or {})
    horizons, removed, blanked, n = {}, 0, 0, 0
    for horizon in HORIZONS:
        items = []
        for item in _dicts(data.get(horizon)):
            why, gone = _cited(item.get("why"), texts, also)
            removed += gone
            title = " ".join((item.get("title") or "").split())
            outcome = " ".join((item.get("outcome") or "").split())
            supporting = " ".join([texts[r] for line in why for r in line["refs"]] + [also])
            if not title or not why or not grounded(title + ". " + outcome, supporting):
                removed += 1
                continue
            for_whom = " ".join((item.get("for_whom") or "").split())
            if for_whom and " ".join(for_whom.lower().split()) not in " ".join(supporting.lower().split()):
                for_whom, blanked = "", blanked + 1
            n += 1
            items.append({
                "id": f"r{n}", "title": title, "for_whom": for_whom, "outcome": outcome, "why": why,
                "open_questions": [i for i in dict.fromkeys(item.get("open_questions") or []) if i in item_ids],
                "origin": "drafted", "said": _SAID.get(item.get("kind") or "", ""),
            })
        removed += _count(data.get(horizon)) - len(_dicts(data.get(horizon)))
        horizons[horizon] = items
    return {"horizons": horizons}, removed, blanked
