"""A debrief: the PM's own notes of one conversation, saved as a source for the seat it was with.

Two things in a debrief are not the other person's words and must never be marked, filed or
cited as theirs: the app's own prompt lines, and what the PM wrote under "What surprised
you?", which is the PM's reading. A new debrief keeps that reading out of the source
altogether (it goes to the PM's notes for the seat); one saved before that still holds it,
so the spans are worked out from the text each time. No other store module is imported here.
"""
from __future__ import annotations

import re

# The three prompts of the Debrief screen in routes.json (form.screens), in its order. A test keeps them in step.
PROMPTS = (("said", "What did they say?"), ("surprised", "What surprised you?"), ("asked_for", "What did they ask you for?"))
OWN_READING = "surprised"  # the prompt whose text is the PM's reading, not what the person said
_LINE = {key: re.compile(r"^[ \t]*" + re.escape(label) + r"[ \t]*$", re.MULTILINE) for key, label in PROMPTS}


def source_text(parts: dict[str, str]) -> str:
    """The text of the source a debrief becomes: what they said and what they asked for, each
    under its prompt. The PM's own reading is left out."""
    return "\n\n".join(f"{label}\n{parts[key]}" for key, label in PROMPTS if key != OWN_READING and parts.get(key))


def not_theirs(text: str) -> list[tuple[int, int]]:
    """Spans of a debrief's text that no line may be taken from: each prompt line, and everything
    under "What surprised you?" up to the next prompt."""
    labels = sorted((m.start(), m.end(), key) for key, pattern in _LINE.items() for m in pattern.finditer(text))
    spans = []
    for n, (start, end, key) in enumerate(labels):
        if key == OWN_READING:
            end = labels[n + 1][0] if n + 1 < len(labels) else len(text)
        spans.append((start, end))
    return spans


def touches(span: tuple[int, int], off_limits: list[tuple[int, int]]) -> bool:
    return any(span[0] < end and start < span[1] for start, end in off_limits)
