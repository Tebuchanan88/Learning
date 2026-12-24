"""What each job asks the model to return. Kept to plain fields (strings,
lists, a fixed set of words) so the API can enforce them as a JSON schema.
The server still checks every value: the schema only fixes the shape."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

Kind = Literal["fact", "decision", "commitment", "request", "opinion", "risk", "question"]


class FoundStatement(BaseModel):
    quote: str
    kind: Kind
    speaker: str
    when_text: str
    item_ids: list[str]


class ReadOut(BaseModel):
    statements: list[FoundStatement]
    mentions: list[str]


class Pair(BaseModel):
    a: str
    b: str


class ConflictOut(BaseModel):
    pairs: list[Pair]


class AnswerQuestion(BaseModel):
    question: str
    quoted: str


class QuestionsOut(BaseModel):
    questions: list[AnswerQuestion]


class QuestionComment(BaseModel):
    quoted: str
    problem: Literal["leading", "hypothetical", "future", "opinion"]
    reworded: str


class QuestionCheckOut(BaseModel):
    comments: list[QuestionComment]


class RequestOut(BaseModel):
    sentences: list[str]


class Line(BaseModel):
    text: str
    refs: list[str]


class ChunkQuote(BaseModel):
    ref: str
    quote: str


class AskLine(BaseModel):
    text: str
    refs: list[str]
    quotes: list[ChunkQuote]


class AskOut(BaseModel):
    covered: bool
    lines: list[AskLine]


class Gap(BaseModel):
    text: str
    item_id: str


class DirectionOut(BaseModel):
    value: list[Line]
    in_the_way: list[Line]
    will_do: list[Line]
    will_not_do: list[Line]
    change_my_mind: list[Line]
    gaps: list[Gap]


class RoadmapItem(BaseModel):
    kind: Literal["follows_direction", "inherited_obligation"]
    title: str
    for_whom: str
    outcome: str
    why: list[Line]
    open_questions: list[str]


class RoadmapOut(BaseModel):
    now: list[RoadmapItem]
    next: list[RoadmapItem]
    later: list[RoadmapItem]
