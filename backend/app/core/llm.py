"""The generation model.

We call Claude through the official `anthropic` SDK rather than `langchain-anthropic`, and wrap it
as an LCEL Runnable in `app/agents/rag_chain.py`. Reason: Phase 2 needs prompt-cache breakpoints,
the Memory Tool, server-side compaction and refusal fallbacks, which are first-class in the SDK.

`FakeLLM` returns scripted answers so unit tests never call a paid API.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Protocol

from app.core.config import Settings

log = logging.getLogger(__name__)


class AnswerLLM(Protocol):
    def generate(self, system: str, user: str) -> str: ...


class AnthropicLLM:
    def __init__(self, settings: Settings) -> None:
        import anthropic

        self._client = anthropic.Anthropic()  # key from ANTHROPIC_API_KEY or `ant auth login`
        self._model = settings.anthropic_model
        self._effort = settings.anthropic_effort
        self._max_tokens = settings.anthropic_max_tokens

    def generate(self, system: str, user: str) -> str:
        response = self._client.beta.messages.create(
            model=self._model,
            max_tokens=self._max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": self._effort},
            # If a safety classifier declines, the API re-runs the request on a fallback
            # model inside the same call instead of returning nothing.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        log.info(
            "llm call model=%s stop=%s in=%s out=%s",
            response.model,
            response.stop_reason,
            response.usage.input_tokens,
            response.usage.output_tokens,
        )
        if response.stop_reason == "refusal":
            return "NOT_IN_CONTEXT"
        return "".join(b.text for b in response.content if b.type == "text").strip()


class FakeLLM:
    """Deterministic stand-in. `responder(system, user) -> str` decides the answer."""

    def __init__(self, responder: Callable[[str, str], str] | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self._responder = responder or (lambda _s, _u: "Based on the contract [doc 1].")

    def generate(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self._responder(system, user)


def build_llm(settings: Settings) -> AnswerLLM:
    if settings.llm_provider == "fake":
        return FakeLLM()
    return AnthropicLLM(settings)
