"""Full-text retrieval over statement quotes, source chunks and the PM's answers."""
from __future__ import annotations

import re
import sqlite3

from ..db import rows

KINDS = ("statement", "chunk", "answer")
_STOP = {
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "does", "for", "from", "has", "have", "how", "i", "in", "is",
    "it", "me", "my", "of", "on", "or", "our", "so", "that", "the", "this", "to", "was", "we", "what", "when", "where",
    "which", "who", "why", "will", "with", "you", "your",
}


def match_query(question: str) -> str:
    """A safe FTS5 query: the question's words, any of them, each quoted."""
    words = [w for w in re.findall(r"\w+", question.lower()) if w not in _STOP and len(w) > 1]
    return " OR ".join(f'"{w}"' for w in dict.fromkeys(words))


def search(conn: sqlite3.Connection, question: str, *, kinds: tuple[str, ...] = KINDS, limit: int = 20) -> dict:
    """Best matches by relevance (bm25), never by recency.

    Returns {"hits": [{kind, ref, source_id, body, score}], "matched": n, "left_out": n, "query": str}.
    ref is a statement id, a source_chunks id or an answer item id (as text).
    Dismissed statements and empty answers are never returned.
    `left_out` is how many matches fell below the limit, for the caller to record.
    """
    query = match_query(question)
    if not query:
        return {"hits": [], "matched": 0, "left_out": 0, "query": ""}
    marks = ",".join("?" * len(kinds))
    base = f"""FROM search_index WHERE search_index MATCH ? AND kind IN ({marks})
               AND NOT (kind = 'statement' AND ref IN (SELECT id FROM statements WHERE status = 'dismissed'))
               AND NOT (kind = 'answer' AND trim(body) = '')"""
    args = [query, *kinds]
    matched = conn.execute("SELECT COUNT(*) " + base, args).fetchone()[0]
    hits = rows(conn.execute("SELECT kind, ref, source_id, body, bm25(search_index) AS score " + base + " ORDER BY score LIMIT ?", [*args, limit]))
    return {"hits": hits, "matched": matched, "left_out": max(0, matched - len(hits)), "query": query}
