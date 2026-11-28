"""The generation model.

We call Claude through the official `anthropic` SDK (not `langchain-anthropic`) and wrap it in LCEL
Runnables where a chain needs it. The SDK exposes everything this project uses first-hand:

- prompt caching       `cache_control` on the stable system prefix (rules + firm playbook)
- structured outputs   `output_config.format` JSON schemas for helper calls (queries, claims, ...)
- Memory Tool          `memory_20250818`; Claude reads/writes per-matter notes, we store them
- context management   server-side clearing of old tool results + compaction of long chats
- refusal fallbacks    `fallbacks="default"` re-runs a declined request on a fallback model

`FakeLLM` implements the same interface with scripted answers so tests never call a paid API.
"""

from __future__ import annotations

import copy
import json
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from app.core.config import Effort, Settings
from app.core.tracing import traced

if TYPE_CHECKING:
    from app.core.usage import TokenMeter

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
CONTEXT_BETA = "context-management-2025-06-27"
COMPACTION_BETA = "compact-2026-01-12"
MEMORY_TOOL = {"type": "memory_20250818", "name": "memory"}

System = str | list[dict]


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    calls: int = 0

    def add(self, other: Usage) -> Usage:
        for f in (
            "input_tokens",
            "output_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
            "calls",
        ):
            setattr(self, f, getattr(self, f) + getattr(other, f))
        return self

    def as_dict(self) -> dict:
        return dict(self.__dict__)

    @classmethod
    def from_api(cls, u: Any) -> Usage:
        return cls(
            input_tokens=getattr(u, "input_tokens", 0) or 0,
            output_tokens=getattr(u, "output_tokens", 0) or 0,
            cache_read_input_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
            cache_creation_input_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
            calls=1,
        )


@dataclass
class LLMReply:
    text: str
    usage: Usage = field(default_factory=Usage)


@dataclass
class ConverseResult:
    text: str
    new_messages: list[dict]  # assistant + tool_result messages to append to the history, as-is
    usage: Usage
    memory_writes: int = 0
    # The user message exactly as it was sent (e.g. after PII redaction) - this, not the
    # original, is what must be stored in the history so the next turn's prefix matches.
    request_message: dict | None = None


class MemoryBackend(Protocol):
    def execute(self, command: dict) -> str: ...


# Events yielded by `converse_stream`:
#   ("text", str)          a streamed text delta
#   ("memory", dict)       Claude ran a memory command: {"command", "path", "ok"}
#   ("final", ConverseResult)
ConverseEvent = tuple[str, Any]


class AnswerLLM(Protocol):
    def generate(
        self, system: System, user: str, *, task: str = "answer", effort: Effort | None = None
    ) -> LLMReply: ...

    def generate_json(self, system: str, user: str, schema: dict, *, task: str) -> dict: ...

    def converse_stream(
        self, system: System, messages: list[dict], *, memory: MemoryBackend | None
    ) -> Iterator[ConverseEvent]: ...


def system_text(system: System) -> str:
    return system if isinstance(system, str) else "\n\n".join(b["text"] for b in system)


def _dump_blocks(content: list[Any]) -> list[dict]:
    """Response blocks -> request params, unchanged (thinking/compaction blocks must round-trip)."""
    return [b.model_dump(mode="json", exclude_none=True) for b in content]


def client_limits(settings: Settings) -> dict[str, Any]:
    """Timeout and retry options for every Claude client, so a hung call fails (and can fall
    back to Bedrock) instead of holding the request for the SDK's 10-minute default."""
    import anthropic

    return {
        # anthropic.Timeout, not httpx.Timeout: the SDK rejects the other HTTP library's type.
        "timeout": anthropic.Timeout(
            settings.anthropic_timeout_seconds, connect=settings.anthropic_connect_timeout_seconds
        ),
        "max_retries": settings.anthropic_max_retries,
    }


class AnthropicLLM:
    def __init__(self, settings: Settings) -> None:
        import anthropic

        key = settings.anthropic_api_key
        limits = client_limits(settings)
        # Explicit key from settings (.env or env var); otherwise the SDK's own lookup
        # (ANTHROPIC_API_KEY, `ant auth login` profile, workload identity, ...).
        self._client = (
            anthropic.Anthropic(api_key=key.get_secret_value(), **limits)
            if key
            else anthropic.Anthropic(**limits)
        )
        self.s = settings
        self.meter: TokenMeter | None = None
        self._bedrock_client = None  # created on first fallback

    def _bedrock(self):
        if self._bedrock_client is None:
            import anthropic

            self._bedrock_client = anthropic.AnthropicBedrock(
                aws_region=self.s.aws_region, **client_limits(self.s)
            )
        return self._bedrock_client

    def _should_fall_back(self, error: Exception) -> bool:
        """Outages only (connection errors and timeouts, 5xx/overload, rate limits) - never a
        bad request, which would fail the same way on Bedrock. APITimeoutError is an
        APIConnectionError, so a call that outlives ANTHROPIC_TIMEOUT_SECONDS falls back too."""
        if not self.s.bedrock_fallback:
            return False
        import anthropic

        if isinstance(error, anthropic.APIConnectionError):
            return True
        status = getattr(error, "status_code", None)
        return isinstance(error, anthropic.APIStatusError) and (status == 429 or status >= 500)

    def with_meter(self, meter: TokenMeter) -> AnthropicLLM:
        """A view of this client (same HTTP client) whose calls are counted and capped by
        `meter`. Calls made through the original are not counted."""
        other = copy.copy(self)
        other.meter = meter
        return other

    # ------------------------------------------------------------------ single calls
    def _create(
        self, *, system: System, messages: list[dict], output_config: dict, task: str
    ) -> tuple[Any, Usage]:
        if self.meter is not None:
            self.meter.check(task)
        model = self.s.model_for(task)
        params = {
            "max_tokens": self.s.anthropic_max_tokens,
            "system": system,
            "messages": messages,
            "output_config": output_config,
        }
        try:
            response = self._client.beta.messages.create(
                model=model, **params, **_fallback_params(model)
            )
        except Exception as e:
            if not self._should_fall_back(e):
                raise
            # Same request on Claude through Bedrock (no server-side `fallbacks` there).
            log.warning("anthropic API failed (%s); task=%s falls back to Bedrock", e, task)
            response = self._bedrock().beta.messages.create(model=bedrock_model_id(model), **params)
        u = Usage.from_api(response.usage)
        _report_usage(response.model or model, u)
        log.info(
            "llm task=%s model=%s stop=%s in=%s out=%s cache_read=%s cache_write=%s",
            task,
            response.model,
            response.stop_reason,
            u.input_tokens,
            u.output_tokens,
            u.cache_read_input_tokens,
            u.cache_creation_input_tokens,
        )
        if self.meter is not None:
            # Priced at the model that answered (a refusal fallback may differ from `model`).
            self.meter.record(task, u, model=response.model or model)
        return response, u

    @traced("claude.generate", run_type="llm")
    def generate(
        self, system: System, user: str, *, task: str = "answer", effort: Effort | None = None
    ) -> LLMReply:
        response, usage = self._create(
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": effort or self.s.anthropic_effort},
            task=task,
        )
        if response.stop_reason == "refusal":
            return LLMReply("NOT_IN_CONTEXT", usage)
        text = "".join(b.text for b in response.content if b.type == "text").strip()
        return LLMReply(text, usage)

    @traced("claude.json", run_type="llm")
    def generate_json(self, system: str, user: str, schema: dict, *, task: str) -> dict:
        response, _ = self._create(
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={
                "effort": self.s.anthropic_helper_effort,
                "format": {"type": "json_schema", "schema": schema},
            },
            task=task,
        )
        if response.stop_reason == "refusal":
            raise RuntimeError(f"helper task {task!r} was declined")
        text = next(b.text for b in response.content if b.type == "text")
        return json.loads(text)

    # ------------------------------------------------------------------ conversations
    @traced("claude.chat", run_type="llm")
    def converse_stream(
        self, system: System, messages: list[dict], *, memory: MemoryBackend | None
    ) -> Iterator[ConverseEvent]:
        """One chat turn: stream text, run memory-tool calls, loop until Claude is done.

        `messages` is the full stored history (append-only) ending with the new user turn.
        Server-side context management keeps it affordable as it grows:
          - clear_tool_uses: drops old memory-tool results once the prompt is large
          - compact:         summarises older turns when the prompt nears the trigger
        """
        convo = list(messages)
        new_messages: list[dict] = []
        usage = Usage()
        writes = 0
        tools = [MEMORY_TOOL] if memory is not None else []
        edits = [
            {
                "type": "clear_tool_uses_20250919",
                "trigger": {"type": "input_tokens", "value": self.s.clear_tool_uses_trigger_tokens},
                "keep": {"type": "tool_uses", "value": self.s.clear_tool_uses_keep},
            },
            {
                "type": "compact_20260112",
                "trigger": {"type": "input_tokens", "value": self.s.compaction_trigger_tokens},
            },
        ]
        model = self.s.model_for("chat")
        fallback = _fallback_params(model)
        betas = [*fallback.pop("betas", []), CONTEXT_BETA, COMPACTION_BETA]
        for _ in range(12):  # hard stop on runaway tool loops
            if self.meter is not None:
                self.meter.check("chat")
            with self._client.beta.messages.stream(
                model=model,
                max_tokens=self.s.anthropic_max_tokens,
                system=system,
                messages=with_history_marker(convo, self.s.prompt_cache_ttl),
                tools=tools,
                context_management={"edits": edits},
                output_config={"effort": self.s.anthropic_effort},
                betas=betas,
                **fallback,
            ) as stream:
                for text in stream.text_stream:
                    yield ("text", text)
                final = stream.get_final_message()
            step = Usage.from_api(final.usage)
            usage.add(step)
            if self.meter is not None:
                self.meter.record("chat", step, model=final.model or model)
            log.info(
                "llm task=chat model=%s stop=%s in=%s out=%s cache_read=%s cache_write=%s",
                final.model,
                final.stop_reason,
                step.input_tokens,
                step.output_tokens,
                step.cache_read_input_tokens,
                step.cache_creation_input_tokens,
            )
            assistant = {"role": "assistant", "content": _dump_blocks(final.content)}
            convo.append(assistant)
            new_messages.append(assistant)

            if final.stop_reason == "pause_turn":
                continue
            tool_uses = [b for b in final.content if b.type == "tool_use"]
            if final.stop_reason != "tool_use" or not tool_uses:
                text = "".join(b.text for b in final.content if b.type == "text").strip()
                if final.stop_reason == "refusal":
                    text = "NOT_IN_CONTEXT"
                _report_usage(final.model or model, usage)  # whole turn, all tool steps
                yield ("final", ConverseResult(text, new_messages, usage, writes, messages[-1]))
                return

            results = []
            for tu in tool_uses:
                ok, output = _run_memory(memory, tu.input)
                writes += int(ok and tu.input.get("command") != "view")
                yield (
                    "memory",
                    {
                        "command": tu.input.get("command"),
                        "path": tu.input.get("path") or tu.input.get("old_path"),
                        "ok": ok,
                    },
                )
                result = {"type": "tool_result", "tool_use_id": tu.id, "content": output}
                if not ok:
                    result["is_error"] = True
                results.append(result)
            tool_msg = {"role": "user", "content": results}
            convo.append(tool_msg)
            new_messages.append(tool_msg)
        raise RuntimeError("chat turn exceeded 12 tool iterations")


def bedrock_model_id(model: str) -> str:
    """claude-sonnet-5-5 -> anthropic.claude-sonnet-5-5 (Bedrock's ID for the same model)."""
    return model if model.startswith("anthropic.") else f"anthropic.{model}"


def _report_usage(model: str, u: Usage) -> None:
    """Attach tokens and estimated cost to the current LangSmith LLM span, so a trace shows what
    each call - and, summed by LangSmith, each request or chat turn - cost. No-op without tracing.

    LangSmith counts `input_tokens` as *all* input, cache included; Anthropic reports cache reads
    and writes separately, so they are added back here and itemised in `input_token_details`.
    """
    from app.core import tracing

    if not tracing.is_enabled():
        return
    from langsmith.run_helpers import get_current_run_tree

    run = get_current_run_tree()
    if run is None:
        return
    from app.core.usage import Prices, prices_for

    p = prices_for(model, Prices())
    total_in = u.input_tokens + u.cache_read_input_tokens + u.cache_creation_input_tokens
    in_cost = (
        u.input_tokens * p.input
        + u.cache_read_input_tokens * p.cache_read
        + u.cache_creation_input_tokens * p.cache_write
    ) / 1_000_000
    out_cost = u.output_tokens * p.output / 1_000_000
    run.set(
        metadata={"ls_provider": "anthropic", "ls_model_name": model},
        usage_metadata={
            "input_tokens": total_in,
            "output_tokens": u.output_tokens,
            "total_tokens": total_in + u.output_tokens,
            "input_token_details": {
                "cache_read": u.cache_read_input_tokens,
                "cache_creation": u.cache_creation_input_tokens,
            },
            "input_cost": round(in_cost, 6),
            "output_cost": round(out_cost, 6),
            "total_cost": round(in_cost + out_cost, 6),
        },
    )


def with_history_marker(messages: list[dict], ttl: str = "5m") -> list[dict]:
    """A copy of `messages` with a cache breakpoint on the last content block.

    The system prompt has its own breakpoint (rules + playbook). This second one moves to the
    newest block on every request, so each request *reads* the whole earlier conversation
    from the cache and *writes* only what was added since the previous request:

        request N:    [system]* [turn 1 .. turn N-1]  [new user msg]*      * = breakpoint
        request N+1:  [system]* [turn 1 .. new user msg][reply][next msg]*
                                └──── read from cache ───┘ └─ written ─┘

    Only the copy sent to the API is changed; the stored history stays byte-for-byte as it was.
    String contents are sent as one text block every time, so the bytes of earlier turns are
    identical from one request to the next (a prefix that changes shape would never match).
    """
    out = []
    for m in messages:
        content = m["content"]
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        out.append({**m, "content": [dict(b) for b in content]})
    if out and out[-1]["content"]:
        from app.agents.prompts import cache_marker

        out[-1]["content"][-1]["cache_control"] = cache_marker(ttl)
    return out


def _fallback_params(model: str) -> dict:
    """Server-side refusal fallback, for models that have one.

    Haiku 5.5 has no server-side fallback: `fallbacks="default"` does nothing there and a list
    of fallback models is a 400, so Haiku requests omit the parameter (and its beta).
    """
    if "haiku" in model:
        return {}
    return {"betas": [FALLBACK_BETA], "fallbacks": "default"}


def _run_memory(memory: MemoryBackend | None, command: dict) -> tuple[bool, str]:
    if memory is None:
        return False, "Error: memory is not available in this session."
    try:
        return True, memory.execute(dict(command))
    except Exception as e:  # report to the model, don't crash the turn
        return False, f"Error: {e}"


# --------------------------------------------------------------------------- test double
ChatResponder = Callable[[list[dict], "MemoryBackend | None"], str]


class FakeLLM:
    """Deterministic stand-in.

    responder(system, user) -> str             for `generate`
    json_responders[task](system, user) -> dict for `generate_json`
    chat_responder(messages, memory) -> str     for `converse_stream` (may call memory.execute)
    """

    def __init__(
        self,
        responder: Callable[[str, str], str] | None = None,
        json_responders: dict[str, Callable[[str, str], dict]] | None = None,
        chat_responder: ChatResponder | None = None,
        usage_per_call: Usage | None = None,
    ) -> None:
        # usage_per_call: pretend token counts, so tests can exercise metering and the cap
        self.usage_per_call = usage_per_call or Usage(calls=1)
        self.meter: TokenMeter | None = None
        self.calls: list[tuple[str, str]] = []
        self.json_calls: list[tuple[str, str]] = []
        self.chat_calls: list[list[dict]] = []
        self._responder = responder or (lambda _s, _u: "Based on the contract [doc 1].")
        self._json = json_responders or {}
        self._chat = chat_responder or (lambda _m, _mem: "Per the clause [doc 1].")

    def with_meter(self, meter: TokenMeter) -> FakeLLM:
        other = copy.copy(self)
        other.meter = meter
        return other

    def _metered(self, task: str) -> Usage:
        u = Usage().add(self.usage_per_call)
        if self.meter is not None:
            self.meter.check(task)
            self.meter.record(task, u)
        return u

    def generate(
        self, system: System, user: str, *, task: str = "answer", effort: Effort | None = None
    ) -> LLMReply:
        usage = self._metered(task)
        self.calls.append((system_text(system), user))
        return LLMReply(self._responder(system_text(system), user), usage)

    def generate_json(self, system: str, user: str, schema: dict, *, task: str) -> dict:
        self._metered(task)
        self.json_calls.append((task, user))
        if task in self._json:
            return self._json[task](system, user)
        return _default_json(task)

    def converse_stream(
        self, system: System, messages: list[dict], *, memory: MemoryBackend | None
    ) -> Iterator[ConverseEvent]:
        usage = self._metered("chat")
        self.chat_calls.append(messages)
        before = getattr(memory, "writes", 0)
        text = self._chat(messages, memory)
        for word in text.split(" "):
            yield ("text", word + " ")
        assistant = {"role": "assistant", "content": [{"type": "text", "text": text}]}
        writes = getattr(memory, "writes", 0) - before
        yield ("final", ConverseResult(text, [assistant], usage, writes, messages[-1]))


# --------------------------------------------------------------------------- PII wrapper
class Redactor(Protocol):
    def redact(self, text: str) -> str: ...
    def restore(self, text: str) -> str: ...
    def restore_obj(self, obj: Any) -> Any: ...


class RedactingLLM:
    """Wraps any AnswerLLM: personal data is replaced with tokens on the way *in*, and the
    real values are put back on the way *out*. The model provider never sees a name.

    The system prompt (rules + playbook) holds no personal data and is left untouched, which also
    keeps it byte-identical for the prompt cache. In a chat only the new user message needs
    redacting: everything older in the history was stored already redacted.
    """

    def __init__(self, inner: AnswerLLM, redactor: Redactor) -> None:
        self.inner = inner
        self.redactor = redactor

    def with_meter(self, meter: TokenMeter) -> RedactingLLM:
        return RedactingLLM(with_meter(self.inner, meter), self.redactor)

    def generate(
        self, system: System, user: str, *, task: str = "answer", effort: Effort | None = None
    ) -> LLMReply:
        reply = self.inner.generate(system, self.redactor.redact(user), task=task, effort=effort)
        return LLMReply(self.redactor.restore(reply.text), reply.usage)

    def generate_json(self, system: str, user: str, schema: dict, *, task: str) -> dict:
        out = self.inner.generate_json(system, self.redactor.redact(user), schema, task=task)
        return self.redactor.restore_obj(out)

    def converse_stream(
        self, system: System, messages: list[dict], *, memory: MemoryBackend | None
    ) -> Iterator[ConverseEvent]:
        from app.services.pii import StreamRestorer

        last = messages[-1]
        if last.get("role") == "user" and isinstance(last.get("content"), str):
            messages = [*messages[:-1], {**last, "content": self.redactor.redact(last["content"])}]
        restorer = StreamRestorer(self.redactor)
        for kind, payload in self.inner.converse_stream(system, messages, memory=memory):
            if kind == "text":
                out = restorer.feed(payload)
                if out:
                    yield ("text", out)
            elif kind == "final":
                tail = restorer.flush()
                if tail:
                    yield ("text", tail)
                payload.text = self.redactor.restore(payload.text)
                yield ("final", payload)
            else:
                yield (kind, payload)


def _default_json(task: str) -> dict:
    return {
        "multi_query": {"queries": []},
        "decompose": {"sub_questions": []},
        "contextualize": {"question": ""},
        "classify_skill": {"skill": "GENERAL"},
        "extract_claims": {"claims": []},
        "verify_claims": {"verdicts": []},
    }.get(task, {})


def with_meter(llm: AnswerLLM, meter: TokenMeter) -> AnswerLLM:
    """`llm` with its calls counted and capped by `meter` (unchanged if it cannot be metered)."""
    fn = getattr(llm, "with_meter", None)
    if fn is None:
        log.warning("%s cannot be metered; token cap not enforced", type(llm).__name__)
        return llm
    return fn(meter)


def build_llm(settings: Settings) -> AnswerLLM:
    if settings.llm_provider == "fake":
        return FakeLLM()
    return AnthropicLLM(settings)
