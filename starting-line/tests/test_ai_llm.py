"""The real wrapper, with the SDK's client replaced by a stub: what is sent, and how each way of failing is reported."""
from __future__ import annotations

import time
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from app import db
from app.ai import schemas
from app.ai.llm import Call, ClaudeLLM, LLMError
from app.store import settings

from .test_ai_flows import Scripted, read
from .test_sources import add

GOOD = schemas.ConflictOut(pairs=[])


GOOD_JSON = '{"pairs": []}'


def message(stop_reason="end_turn", text=GOOD_JSON, model="claude-opus-5-6", iterations=None):
    """A final message as the SDK builds it: thinking first, then the JSON in the last text block."""
    content = [SimpleNamespace(type="thinking", thinking="")] + ([SimpleNamespace(type="text", text=text)] if text is not None else [])
    usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0, cache_creation_input_tokens=0, iterations=iterations)
    return SimpleNamespace(stop_reason=stop_reason, content=content, usage=usage, model=model)


class StubClient:
    """Stands where anthropic.Anthropic() would. `replies` are messages to return or exceptions to raise, in order."""

    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs):
        self.sent.append(kwargs)
        reply = self.replies.pop(0)
        outer = self

        class Manager:
            def __enter__(self):
                if isinstance(reply, Exception):
                    raise reply
                return SimpleNamespace(get_final_message=lambda: reply)

            def __exit__(self, *exc):
                return False

        return Manager()


def call(**kw) -> Call:
    return Call(job="conflicts", system="INSTRUCTIONS", prefix="ROUTE QUESTIONS", user="<m>data</m>", schema=schemas.ConflictOut, **kw)


def status_error(cls, status):
    response = httpx2.Response(status, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    return cls("upstream said no", response=response, body=None)


def test_request_shape_follows_the_api_guide():
    client = StubClient(message())
    assert ClaudeLLM(client).run(call(effort="high", max_tokens=64000), "claude-opus-5-6") == GOOD
    sent = client.sent[0]
    assert sent["model"] == "claude-opus-5-6" and sent["max_tokens"] == 64000
    assert sent["thinking"] == {"type": "adaptive"} and sent["output_config"]["effort"] == "high"
    # the schema is sent as output_config.format; the SDK is not asked to parse (it would do so before stop_reason is known)
    assert "output_format" not in sent
    fmt = sent["output_config"]["format"]
    assert fmt["type"] == "json_schema" and fmt["schema"]["properties"]["pairs"]["type"] == "array" and fmt["schema"]["additionalProperties"] is False
    assert sent["betas"] == ["server-side-fallback-2026-07-01"] and sent["fallbacks"] == "default"
    assert sent["system"] == [{"type": "text", "text": "INSTRUCTIONS"},
                              {"type": "text", "text": "ROUTE QUESTIONS", "cache_control": {"type": "ephemeral"}}]
    assert sent["messages"] == [{"role": "user", "content": "<m>data</m>"}]
    assert "temperature" not in sent and "tool_choice" not in sent


CUT = '{"pairs":[{"a":"s1","b":"s'  # what a reply looks like when it stops part-way


@pytest.mark.parametrize("stop_reason, text, code", [
    ("refusal", None, "claude_declined"), ("max_tokens", None, "claude_cut_off"),
    ("refusal", CUT, "claude_declined"), ("max_tokens", CUT, "claude_cut_off"),  # stopped after the JSON had begun
])
def test_refusal_and_cut_off_are_errors_not_output_and_are_not_sent_again(stop_reason, text, code):
    client = StubClient(message(stop_reason, text))
    with pytest.raises(LLMError) as err:
        ClaudeLLM(client).run(call(), "m")
    assert err.value.code == code and err.value.status == 502 and len(client.sent) == 1


def test_schema_failure_or_an_unreadable_whole_reply_is_sent_once_more_then_reported():
    client = StubClient(message("schema_enforcement_failed", None), message())
    assert ClaudeLLM(client).run(call(), "m") == GOOD and len(client.sent) == 2
    client = StubClient(message("end_turn", '{"pairs": "not a list"}'), message())
    assert ClaudeLLM(client).run(call(), "m") == GOOD and len(client.sent) == 2
    client = StubClient(message("schema_enforcement_failed", CUT), message("end_turn", CUT))
    with pytest.raises(LLMError) as err:
        ClaudeLLM(client).run(call(), "m")
    assert err.value.code == "claude_bad_shape" and len(client.sent) == 2


def test_the_model_that_answered_is_reported():
    out, served = ClaudeLLM(StubClient(message())).run_served(call(), "claude-opus-5-6")
    assert out == GOOD and served.model == "claude-opus-5-6" and not served.fallback and served.note("claude-opus-5-6") == ""
    fell_back = message(model="claude-opus-4-8", iterations=[SimpleNamespace(type="message"), SimpleNamespace(type="fallback_message")])
    _, served = ClaudeLLM(StubClient(fell_back)).run_served(call(), "claude-opus-5-6")
    assert served.model == "claude-opus-4-8" and served.fallback
    assert served.note("claude-opus-5-6") == "claude-opus-5-6 declined this request, so it was done by claude-opus-4-8."


@pytest.mark.parametrize("exc, code, status", [
    (status_error(anthropic.AuthenticationError, 401), "claude_credentials", 503),
    (status_error(anthropic.PermissionDeniedError, 403), "claude_permission", 503),
    (status_error(anthropic.NotFoundError, 404), "claude_model", 502),
    (status_error(anthropic.RateLimitError, 429), "claude_busy", 503),
    (status_error(anthropic.BadRequestError, 400), "claude_rejected", 502),
    (status_error(anthropic.InternalServerError, 529), "claude_unavailable", 503),
    (anthropic.APITimeoutError(httpx2.Request("POST", "https://api.anthropic.com")), "claude_timeout", 503),
    (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com")), "claude_unreachable", 503),
    (TypeError("Could not resolve authentication method. Expected one of api_key, auth_token"), "no_credentials", 503),
])
def test_each_sdk_error_becomes_a_sentence(exc, code, status):
    with pytest.raises(LLMError) as err:
        ClaudeLLM(StubClient(exc)).run(call(), "claude-opus-5-6")
    assert err.value.code == code and err.value.status == status and err.value.message.endswith((".", "no"))


def test_no_database_session_is_held_across_a_model_call(started, conn):
    """Every job must call the model with no write transaction open: here the 'model' itself
    writes to the database, which would wait 30 seconds and fail if one were."""
    path = started.config.db_path

    def writes(out):
        def run(_call):
            with db.session(path) as c:
                settings.put(c, "probe", "x")
            return out
        return run

    started.put("/api/answers/A1.1", json={"text": "Held steady until the budget round.", "basis": "told"})
    started.app.state.llm = Scripted(
        read=writes(schemas.ReadOut(statements=[schemas.FoundStatement(quote="Dana Okoro thinks the March date is not realistic.", kind="risk", speaker="", when_text="", item_ids=["A1.1"])], mentions=[])),
        conflicts=writes(schemas.ConflictOut(pairs=[])), questions=writes(schemas.QuestionsOut(questions=[])),
        request=writes(schemas.RequestOut(sentences=["One.", "Two.", "Three."])), ask=writes(schemas.AskOut(covered=False, lines=[])),
        direction=writes(schemas.DirectionOut(value=[], in_the_way=[], will_do=[], will_not_do=[], change_my_mind=[], gaps=[])),
        roadmap=writes(schemas.RoadmapOut(now=[], next=[], later=[])))
    began = time.monotonic()
    assert read(started, add(started)["id"])["status"] == "read"
    for path_ in ("/api/ai/find-conflicts/A1.1", "/api/ai/question-answer/A1.1", "/api/ai/draft-request/ca-manager", "/api/distill/direction", "/api/distill/roadmap"):
        assert started.post(path_).status_code in (200, 201), path_
    assert started.post("/api/ai/ask", json={"question": "Is the March date realistic?"}).status_code == 201
    assert {c.job for c in started.app.state.llm.calls} == {"read", "conflicts", "questions", "request", "ask", "direction", "roadmap"}
    assert time.monotonic() - began < 15
