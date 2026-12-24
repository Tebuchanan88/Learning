"""The grounding rules, as code. The Claude layer must pass everything through here.

- locate_quote / locate_name: a quote or a name counts only if it is an exact
  piece of the source text (whitespace-normalised, mapped back to offsets).
- keep_cited: a drafted sentence counts only if it cites a reference that was
  in the supplied context.
- rests_on: what a line rests on is worked out from its references, never
  chosen by the model.

References are short strings: "s<statement id>" (for example "s12") for a
statement from a source, "a:<item id>" (for example "a:A1.1") for one of
the PM's answers, and "d<version row id>.<n>" (for example "d3.2") for the n-th
sentence of a direction the PM adopted. Only a roadmap cites a direction.
"""
from __future__ import annotations

import json
import re
import sqlite3

MIN_QUOTE_CHARS = 10
CHUNK_TARGET = 12_000
CHUNK_OVERLAP = 400
# The sections of a direction, in the order its sentences are numbered for citing (ai/validate.SECTIONS is this).
DIRECTION_SECTIONS = ("value", "in_the_way", "will_do", "will_not_do", "change_my_mind")
BASIS_ORDER = ["guess", "told", "seen", "document", "direction"]


def _normalise(text: str) -> tuple[str, list[int]]:
    """Collapse each run of whitespace to one space. Returns the new text and,
    for every character in it, its offset in the original."""
    out: list[str] = []
    offsets: list[int] = []
    in_space = False
    for i, ch in enumerate(text):
        if ch.isspace():
            if not in_space and out:
                out.append(" ")
                offsets.append(i)
            in_space = True
        else:
            out.append(ch)
            offsets.append(i)
            in_space = False
    if out and out[-1] == " ":
        out.pop()
        offsets.pop()
    return "".join(out), offsets


class SourceText:
    """A source text prepared once for many lookups."""

    def __init__(self, text: str):
        self.text = text
        self.norm, self._offsets = _normalise(text)

    def _to_original(self, n_start: int, n_end: int) -> tuple[int, int]:
        return self._offsets[n_start], self._offsets[n_end - 1] + 1

    def locate(self, quote: str, within: tuple[int, int] | None = None, min_chars: int = MIN_QUOTE_CHARS) -> tuple[int, int] | None:
        """Offsets (start, end) of `quote` in the original text, or None.

        `within` is a span of the original text (a chunk) to look in first;
        if the quote is not there the whole text is searched.
        """
        needle, _ = _normalise(quote or "")
        if len(needle) < min_chars:
            return None
        found = -1
        if within:
            for n_pos in self._find_all(needle):
                start, end = self._to_original(n_pos, n_pos + len(needle))
                if start >= within[0] and end <= within[1]:
                    return start, end
        found = self.norm.find(needle)
        if found < 0:
            return None
        return self._to_original(found, found + len(needle))

    def _find_all(self, needle: str):
        pos = self.norm.find(needle)
        while pos >= 0:
            yield pos
            pos = self.norm.find(needle, pos + 1)

    def has_name(self, name: str) -> str | None:
        """The name as written in the source if it appears there as whole words, else None."""
        needle, _ = _normalise(name or "")
        if len(needle) < 2 or len(needle) > 120:
            return None
        match = re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", self.norm)
        return match.group(0) if match else None

    def has_phrase(self, phrase: str) -> bool:
        """True if a short phrase (a speaker, a date as written) is in the source."""
        needle, _ = _normalise(phrase or "")
        return bool(needle) and needle in self.norm


def locate_quote(text: str, quote: str, within: tuple[int, int] | None = None) -> tuple[int, int] | None:
    return SourceText(text).locate(quote, within)


def split_chunks(text: str, target: int = CHUNK_TARGET, overlap: int = CHUNK_OVERLAP) -> list[tuple[int, int]]:
    """Spans of about `target` characters, cut at paragraph boundaries where
    there is one, each starting a little before the last one ended."""
    spans: list[tuple[int, int]] = []
    n, pos = len(text), 0
    while pos < n:
        end = min(pos + target, n)
        if end < n:
            floor = pos + target // 2
            for sep in ("\n\n", "\n", ". ", " "):
                cut = text.rfind(sep, floor, end)
                if cut >= 0:
                    end = cut + len(sep)
                    break
        if text[pos:end].strip():
            spans.append((pos, end))
        if end >= n:
            break
        nxt = end
        window = max(pos + 1, end - overlap)
        for sep in ("\n\n", "\n", ". ", " "):
            back = text.rfind(sep, window, end - len(sep))
            if back >= 0:
                nxt = back + len(sep)
                break
        pos = nxt if nxt > pos else end
    return spans


# ---- references ----

def statement_ref(statement_id: int) -> str:
    return f"s{statement_id}"


def answer_ref(item_id: str) -> str:
    return f"a:{item_id}"


def direction_ref(distillation_id: int, n: int) -> str:
    """The n-th sentence (from 1, section by section) of one adopted direction."""
    return f"d{distillation_id}.{n}"


def parse_ref(ref: str) -> tuple[str, str | int | tuple[int, int]] | None:
    """('statement', 12), ('answer', 'A1.1') or ('direction', (3, 2)): the second sentence of
    the direction stored as version row 3. None if it is not a reference."""
    if not isinstance(ref, str):
        return None
    ref = ref.strip()
    if re.fullmatch(r"s\d{1,12}", ref):
        return "statement", int(ref[1:])
    match = re.fullmatch(r"d(\d{1,12})\.(\d{1,4})", ref)
    if match:
        return "direction", (int(match.group(1)), int(match.group(2)))
    if ref.startswith("a:") and len(ref) > 2:
        return "answer", ref[2:]
    return None


def direction_sentence(conn: sqlite3.Connection, where: tuple[int, int]) -> dict | None:
    """The sentence a direction reference points at: {distillation_id, version, adopted_at,
    section, text}. Only an adopted direction can be cited: it is a record and does not change."""
    row = conn.execute("SELECT id, version, adopted_at, content FROM distillations WHERE id = ? AND kind = 'direction' AND status = 'adopted'",
                       (where[0],)).fetchone()
    if not row:
        return None
    n = 0
    sections = json.loads(row["content"]).get("sections", {})
    for name in DIRECTION_SECTIONS:
        for line in sections.get(name, []):
            n += 1
            if n == where[1]:
                return {"distillation_id": row["id"], "version": row["version"], "adopted_at": row["adopted_at"], "section": name, "text": line.get("text", "")}
    return None


def keep_cited(lines: list[dict], allowed: set[str]) -> tuple[list[dict], int]:
    """Keep only lines that cite at least one reference from `allowed`.

    `lines` is [{"text", "refs", ...}]. References not in `allowed` are taken
    off the line; a line left with none, or with no text, is removed.
    Returns (kept lines, number removed).
    """
    kept, removed = [], 0
    for line in lines or []:
        text = (line.get("text") or "").strip() if isinstance(line, dict) else ""
        refs = [r.strip() for r in (line.get("refs") or []) if isinstance(r, str)] if isinstance(line, dict) else []
        valid = [r for r in dict.fromkeys(refs) if r in allowed]
        if text and valid:
            kept.append({**line, "text": text, "refs": valid})
        else:
            removed += 1
    return kept, removed


def rests_on(conn: sqlite3.Connection, refs: list[str]) -> list[str]:
    """What a line rests on, from its references: any of guess (the PM's
    guess), told, seen, document, direction (a sentence of a direction the PM adopted). Ordered weakest first. Unknown references
    count for nothing."""
    found: set[str] = set()
    for ref in refs or []:
        parsed = parse_ref(ref)
        if not parsed:
            continue
        if parsed[0] == "statement":
            if conn.execute("SELECT 1 FROM statements WHERE id = ?", (parsed[1],)).fetchone():
                found.add("document")
        elif parsed[0] == "direction":
            if direction_sentence(conn, parsed[1]):
                found.add("direction")
        else:
            row = conn.execute("SELECT basis FROM answers WHERE item_id = ? AND trim(text) <> ''", (parsed[1],)).fetchone()
            if row:
                found.add(row["basis"])
    return [b for b in BASIS_ORDER if b in found]
