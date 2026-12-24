"""FakeLLM: a stand-in for Claude that needs no key and no network.

Chosen by STARTING_LINE_FAKE_LLM=1. It builds schema-valid output from the
material it is handed (the Call's payload), by simple fixed rules, so the
whole flow can be exercised in tests and in the end-to-end smoke. It is not
a model: what it returns says nothing about how Claude behaves.
"""
from __future__ import annotations

import re

import pydantic

from . import schemas
from .llm import LLM, STAND_IN, Call, Served

_NAME = re.compile(r"\b[A-Z][a-z]+ [A-Z][a-z]+\b")
_NEG = re.compile(r"\b(not|never|no longer|won't|cannot)\b", re.I)
_WHEN = re.compile(r"\b(?:by|until|before|in) (?:the )?(?:January|February|March|April|May|June|July|August|September|October|November|December)\b")
_KINDS = [
    ("question", re.compile(r"\?\s*$")),
    ("opinion", re.compile(r"\b(would (definitely|certainly|love|happily)|sounds (great|good)|looks great)\b", re.I)),  # a compliment or a promise in passing
    ("commitment", re.compile(r"\b(promised|we will|i will|will deliver|committed|ships)\b", re.I)),
    ("decision", re.compile(r"\b(decided|agreed|is to be|signed off)\b", re.I)),
    ("request", re.compile(r"\b(asked for|please|can you|could you|needs? us to)\b", re.I)),
    ("risk", re.compile(r"\b(risk|worried|concern|not realistic|may slip)\b", re.I)),
    ("opinion", re.compile(r"\b(thinks?|believes?|feels?|in my view)\b", re.I)),
]


_QUESTION_PROBLEMS = [
    ("leading", re.compile(r"^(don't|doesn't|wouldn't|isn't|aren't|do you agree)\b|, right\?|\bsound right\b", re.I)),
    ("hypothetical", re.compile(r"\b(would you|if we|if you could|if it had)\b", re.I)),
    ("future", re.compile(r"\b(will you|will your|going to|next (week|month|quarter|year))\b", re.I)),
    ("opinion", re.compile(r"\b(do you (think|like|feel)|what do you think|how do you feel)\b", re.I)),
]


def _sentences(text: str) -> list[str]:
    out = []
    for para in re.split(r"\n\s*\n", text):
        out += [s.strip() for s in re.findall(r"[^.!?]+[.!?]", para) if len(s.strip()) >= 20]
    return out


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{5,}", text.lower())}


def _kind(sentence: str) -> str:
    return next((kind for kind, pattern in _KINDS if pattern.search(sentence)), "fact")


def _short(text: str, words: int = 8) -> str:
    return " ".join(text.split()[:words])


class FakeLLM(LLM):
    name = "fake"
    stand_in = True

    def run(self, call: Call, model: str) -> pydantic.BaseModel:
        return getattr(self, "_" + call.job)(call.payload)

    def run_served(self, call: Call, model: str) -> tuple[pydantic.BaseModel, Served]:
        # Whatever model is configured, none was used: the record says the stand-in, never a Claude model's name.
        return self.run(call, model), Served(STAND_IN, stand_in=True)

    def _read(self, p: dict) -> schemas.ReadOut:
        found = []
        for sentence in _sentences(p["text"]):
            words = _words(sentence)
            items = [q["id"] for q in p.get("questions", []) if words & _words(q["question"])][:2]
            speaker = _NAME.match(sentence)
            when = _WHEN.search(sentence)
            found.append(schemas.FoundStatement(quote=sentence, kind=_kind(sentence), speaker=speaker.group(0) if speaker else "",
                                                when_text=when.group(0) if when else "", item_ids=items))
        return schemas.ReadOut(statements=found, mentions=list(dict.fromkeys(_NAME.findall(p["text"]))))

    def _conflicts(self, p: dict) -> schemas.ConflictOut:
        entries = [(f"s{s['id']}", s["quote"]) for s in p["statements"]]
        if p.get("answer"):
            entries.append(("answer", p["answer"]))
        pairs = []
        for i, (a, a_text) in enumerate(entries):
            for b, b_text in entries[i + 1:]:
                if bool(_NEG.search(a_text)) != bool(_NEG.search(b_text)) and _words(a_text) & _words(b_text):
                    pairs.append(schemas.Pair(a=a, b=b))
        return schemas.ConflictOut(pairs=pairs)

    def _questions(self, p: dict) -> schemas.QuestionsOut:
        answer = p["answer"].strip()
        out = [schemas.AnswerQuestion(question="What does this rest on?", quoted=_short(answer, 5))]
        vague = re.search(r"\b(soon|most|some|many|probably)\b", answer)
        if vague:
            out.append(schemas.AnswerQuestion(question="How would you put a figure or a date on this?", quoted=vague.group(0)))
        return schemas.QuestionsOut(questions=out)

    def _question_check(self, p: dict) -> schemas.QuestionCheckOut:
        comments = []
        for q in p["questions"]:
            for problem, pattern in _QUESTION_PROBLEMS:
                if pattern.search(q):
                    comments.append(schemas.QuestionComment(quoted=q, problem=problem, reworded="When did this last happen, and what did you do then?"))
                    break
        return schemas.QuestionCheckOut(comments=comments)

    def _request(self, p: dict) -> schemas.RequestOut:
        topic = (p.get("topics") or ["the product"])[0].rstrip("?.")
        return schemas.RequestOut(sentences=[
            f"I am the product manager for {p.get('product') or 'the product'}.".replace("..", "."),
            f"I would like to ask you about this: {topic}.",
            "Could you spare half an hour for it?",
        ])

    def _ask(self, p: dict) -> schemas.AskOut:
        lines = []
        for ex in p["excerpts"][:3]:
            text = " ".join(ex["text"].split())
            quotes = [schemas.ChunkQuote(ref=ex["ref"], quote=text[:80])] if ex["ref"].startswith("c") else []
            lead = "You wrote" if ex["ref"].startswith("a:") else "The material says"
            lines.append(schemas.AskLine(text=f"{lead}: {_short(text, 14)}", refs=[] if quotes else [ex["ref"]], quotes=quotes))
        return schemas.AskOut(covered=bool(lines), lines=lines)

    def _direction(self, p: dict) -> schemas.DirectionOut:
        def lines(pick, lead):
            return [schemas.Line(text=f"{lead}: {_short(e['text'], 14)}", refs=[e["ref"]]) for e in p["entries"] if pick(e)][:4]
        return schemas.DirectionOut(
            value=lines(lambda e: e["type"] == "answer" and e.get("basis") != "guess", "You wrote"),
            in_the_way=lines(lambda e: e.get("kind") == "risk", "A risk on record"),
            will_do=lines(lambda e: e.get("kind") in ("commitment", "decision") and not _NEG.search(e["text"]), "On record"),
            will_not_do=lines(lambda e: e.get("kind") in ("commitment", "decision") and _NEG.search(e["text"]), "On record"),
            change_my_mind=lines(lambda e: e["type"] == "answer" and e.get("basis") == "guess", "This is still your guess"),
            gaps=[schemas.Gap(text="The material does not answer this yet.", item_id=i) for i in p.get("open_items", [])[:2]],
        )

    def _roadmap(self, p: dict) -> schemas.RoadmapOut:
        # The stand-in calls everything follows_direction. The server works the kind out from the citations.
        def item(e, lead="On record"):
            return schemas.RoadmapItem(kind="follows_direction", title=_short(e["text"], 6), for_whom="", outcome="What is on record here is done.",
                                       why=[schemas.Line(text=f"{lead}: {_short(e['text'], 14)}", refs=[e["ref"]])],
                                       open_questions=p.get("open_items", [])[:1])

        def items(pick):
            return [item(e) for e in p["entries"] if pick(e)][:5]
        # Sentences of the direction about what will be done and what is in the way. The server shows an item that cites
        # only a sentence which itself repeats a commitment as inherited, so both groups can turn up under Next.
        chosen = [item(e, "Your direction says") for e in p["entries"] if e["type"] == "direction" and e.get("section") in ("will_do", "in_the_way")][:4]
        return schemas.RoadmapOut(
            now=items(lambda e: e.get("kind") == "commitment"),
            next=chosen + items(lambda e: e.get("kind") in ("decision", "request") or e["type"] == "answer"),
            later=items(lambda e: e.get("kind") == "risk"),
        )
