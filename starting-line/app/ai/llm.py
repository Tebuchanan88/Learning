"""One wrapper around the model. Jobs build a Call and hand it to an LLM.

ClaudeLLM is the real one (the official anthropic SDK). FakeLLM (fake.py) is
chosen by STARTING_LINE_FAKE_LLM=1. With neither a key nor the fake, get_llm
raises LLMError 503 "No Claude credentials are configured" and the rest of
the app carries on.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field

import anthropic
import pydantic
from fastapi import Request

from ..config import Config
from ..errors import ApiError

log = logging.getLogger("starting_line.ai")

FALLBACK_BETA = "server-side-fallback-2026-07-01"
NO_CREDENTIALS = ("No Claude credentials are configured. Run `ant auth login` or set ANTHROPIC_API_KEY where the app runs, "
                  "then start it again. Everything that does not need Claude still works.")


class LLMError(ApiError):
    """A Claude call that did not produce usable output. `message` is a sentence the PM can read."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(status, code, message)


@dataclass
class Call:
    job: str                      # read | conflicts | questions | request | ask | direction | roadmap
    system: str                   # the instructions: goal, audience, rules. The same for every call of this job
    prefix: str                   # stable reference material (the route's questions). Cached with the instructions
    user: str                     # this request's material, delimited as data
    schema: type[pydantic.BaseModel]
    payload: dict = field(default_factory=dict)  # the same material as a structure. Only FakeLLM reads it
    effort: str = "medium"        # low | medium | high | xhigh | max
    max_tokens: int = 32000


STAND_IN = "the stand-in"  # what is recorded as the model when FakeLLM did the work
STAND_IN_NOTE = "This was made by the stand-in (STARTING_LINE_FAKE_LLM=1), not by Claude: it is built from your text by fixed rules."


@dataclass
class Served:
    """Which model wrote a reply. `fallback` is True when the model asked for declined the
    request and the API ran it on another one. `stand_in` is True when no model wrote it:
    the stand-in did, and nothing may then carry a Claude model's name."""
    model: str
    fallback: bool = False
    stand_in: bool = False

    def note(self, asked: str) -> str:
        """A sentence for the PM when something other than the model asked for did the work, else ''."""
        if self.stand_in:
            return STAND_IN_NOTE
        if not self.fallback and self.model == asked:
            return ""
        return f"{asked} declined this request, so it was done by {self.model}." if self.fallback else f"This was done by {self.model}."


def maker(by) -> str:
    """Who to name in a sentence about work done or to be done: "Claude", or "the stand-in" when
    `by` (an LLM, or the Served record of a reply) is the stand-in. The stand-in never passes as Claude."""
    return STAND_IN if getattr(by, "stand_in", False) else "Claude"


class LLM:
    name = "none"
    stand_in = False  # True for the stand-in, which is not a model

    def run(self, call: Call, model: str) -> pydantic.BaseModel:  # pragma: no cover - interface
        raise NotImplementedError

    def run_served(self, call: Call, model: str) -> tuple[pydantic.BaseModel, Served]:
        """The output and which model wrote it."""
        return self.run(call, model), Served(model)


class ClaudeLLM(LLM):
    name = "claude"

    def __init__(self, client: anthropic.Anthropic | None = None):
        self.client = client or anthropic.Anthropic()

    def run(self, call: Call, model: str) -> pydantic.BaseModel:
        return self.run_served(call, model)[0]

    def run_served(self, call: Call, model: str) -> tuple[pydantic.BaseModel, Served]:
        # The schema goes to the API as output_config.format and the reply is parsed here, after
        # stop_reason has been read: a reply that was cut off or declined part-way is half a JSON
        # document, and that must be reported as what it is, not as a reply of the wrong shape.
        # Only a schema failure or an unreadable complete reply can succeed when sent again; once.
        for attempt in (1, 2):
            message = self._send(call, model)
            reason = message.stop_reason
            if reason == "refusal":
                raise LLMError(502, "claude_declined", "Claude declined to work on this material. Nothing was filed from this request.")
            if reason == "max_tokens":
                raise LLMError(502, "claude_cut_off", "Claude's reply was cut off before it finished, so none of it was used. Nothing was filed from this request.")
            if reason == "end_turn":
                text = next((block.text for block in reversed(message.content) if block.type == "text"), "")
                try:
                    out = call.schema.model_validate_json(text)
                except pydantic.ValidationError as exc:
                    log.warning("job %s: reply did not parse (%s errors), attempt %s", call.job, exc.error_count(), attempt)
                    continue
                self._log_usage(call, message)
                fallback = any(getattr(entry, "type", "") == "fallback_message" for entry in (getattr(message.usage, "iterations", None) or []))
                return out, Served(message.model or model, fallback)
            log.warning("job %s: unusable reply (stop_reason=%s), attempt %s", call.job, reason, attempt)
        raise LLMError(502, "claude_bad_shape", "Claude's reply did not have the expected shape, twice. Nothing was filed from this request. Try again.")

    def _send(self, call: Call, model: str):
        system = [{"type": "text", "text": call.system}]
        if call.prefix:
            system.append({"type": "text", "text": call.prefix})
        system[-1]["cache_control"] = {"type": "ephemeral"}  # instructions + route questions: the stable prefix
        try:
            # Streamed so a long reply cannot hit an HTTP timeout; the SDK builds the final message.
            with self.client.beta.messages.stream(
                model=model,
                max_tokens=call.max_tokens,
                thinking={"type": "adaptive"},
                output_config={"effort": call.effort, "format": {"type": "json_schema", "schema": anthropic.transform_schema(call.schema)}},
                betas=[FALLBACK_BETA],
                fallbacks="default",  # if the model declines for policy reasons the API retries on its default fallback
                system=system,
                messages=[{"role": "user", "content": call.user}],
            ) as stream:
                return stream.get_final_message()
        except TypeError as exc:
            if "authentication" in str(exc).lower():
                raise LLMError(503, "no_credentials", NO_CREDENTIALS) from exc
            raise
        except anthropic.AuthenticationError as exc:
            raise LLMError(503, "claude_credentials", "Claude did not accept the credentials the app is running with. Check the key or sign in again.") from exc
        except anthropic.PermissionDeniedError as exc:
            raise LLMError(503, "claude_permission", f"These credentials are not allowed to use the model {model}.") from exc
        except anthropic.NotFoundError as exc:
            raise LLMError(502, "claude_model", f"The model {model} was not found. Change the model in Settings.") from exc
        except anthropic.RateLimitError as exc:
            raise LLMError(503, "claude_busy", "Claude is rate limited for this account right now. Wait a minute and try again.") from exc
        except anthropic.BadRequestError as exc:
            raise LLMError(502, "claude_rejected", f"Claude rejected the request: {_short(exc)}") from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                raise LLMError(503, "claude_unavailable", f"Claude had a server error ({exc.status_code}). Try again shortly.") from exc
            raise LLMError(502, "claude_error", f"Claude returned an error ({exc.status_code}): {_short(exc)}") from exc
        except anthropic.APITimeoutError as exc:
            raise LLMError(503, "claude_timeout", "Claude did not answer in time. Try again.") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError(503, "claude_unreachable", "The app could not reach Claude. Check the network where it runs.") from exc

    @staticmethod
    def _log_usage(call: Call, message) -> None:
        usage = message.usage
        log.info("job %s: model=%s in=%s cache_read=%s cache_write=%s out=%s", call.job, message.model, usage.input_tokens,
                 usage.cache_read_input_tokens, usage.cache_creation_input_tokens, usage.output_tokens)


def _short(exc: anthropic.APIStatusError) -> str:
    text = " ".join(str(getattr(exc, "message", "") or exc).split())
    return text if len(text) <= 300 else text[:299] + "\u2026"


# ---- which LLM this app uses ----

_lock = threading.Lock()
_real: ClaudeLLM | None = None


def has_credentials() -> bool:
    """True if the SDK can find credentials (a key, a token, or an `ant auth login` profile).
    Nothing is sent anywhere."""
    try:
        client = anthropic.Anthropic()
    except Exception:  # the SDK refuses to build a client when a named profile is missing
        return False
    return bool(client.api_key or client.auth_token or getattr(client, "credentials", None))


def status(config: Config) -> dict:
    """For the Settings screen: can Claude features run, and why not."""
    if config.fake_llm:
        return {"available": True, "kind": "fake", "message": "A stand-in for Claude is in use (STARTING_LINE_FAKE_LLM=1). Nothing is sent to Claude."}
    if has_credentials():
        return {"available": True, "kind": "claude", "message": ""}
    return {"available": False, "kind": "none", "message": NO_CREDENTIALS}


def get_llm(config: Config, override: LLM | None = None) -> LLM:
    global _real
    if override is not None:
        return override
    if config.fake_llm:
        from .fake import FakeLLM
        return FakeLLM()
    if not has_credentials():
        raise LLMError(503, "no_credentials", NO_CREDENTIALS)
    with _lock:
        if _real is None:
            _real = ClaudeLLM()
        return _real


def llm_for(request: Request) -> LLM:
    """The LLM for this app instance. Tests set app.state.llm to script the model."""
    return get_llm(request.app.state.config, getattr(request.app.state, "llm", None))
