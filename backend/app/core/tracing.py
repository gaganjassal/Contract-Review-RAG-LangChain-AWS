"""LangSmith tracing: one trace per request, with retrieval, LLM and verification spans.

    LANGSMITH_TRACING=true + LANGSMITH_API_KEY=...   -> traces in project LANGSMITH_PROJECT

Three rules this module enforces:

1. **Fail loudly.** If tracing is switched on but the key is missing or rejected, the app refuses
   to start (`auth_check`). The classic failure is a typo'd key that silently produces an empty
   dashboard for weeks; here it's a startup error you can't miss.
2. **Release tags.** Every span carries `release=<RELEASE>` (e.g. a git SHA), so a quality change
   can be traced back to the deploy that caused it.
3. **No personal data in traces.** Inputs and outputs pass through the same PII redactor as the
   LLM calls before they are sent to LangSmith - a tracing vendor is a third party too.

When tracing is off, `@traced` is a plain pass-through with no overhead beyond one check.
"""

from __future__ import annotations

import dataclasses
import functools
import inspect
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.core.config import Settings

log = logging.getLogger(__name__)


class TracingConfigError(RuntimeError):
    pass


@dataclass
class _Tracing:
    client: Any
    project: str
    address: dict | None
    tags: list[str]
    metadata: dict
    scrub: Callable[[dict], dict]


_ACTIVE: _Tracing | None = None


@dataclass
class TracingStatus:
    enabled: bool
    project: str | None = None
    release: str | None = None
    detail: str = ""
    extra: dict = field(default_factory=dict)


def configure(
    settings: Settings,
    redact: Callable[[str], str] | None = None,
    client_factory: Callable[..., Any] | None = None,
) -> TracingStatus:
    """Set up tracing from settings. Raises TracingConfigError instead of degrading silently."""
    global _ACTIVE
    _ACTIVE = None
    if not settings.langsmith_tracing:
        return TracingStatus(False, detail="LANGSMITH_TRACING is off")
    if settings.langsmith_api_key is None:
        raise TracingConfigError(
            "LANGSMITH_TRACING=true but LANGSMITH_API_KEY is not set - refusing to start with "
            "tracing that would silently record nothing."
        )
    if client_factory is None:
        from langsmith import Client as client_factory  # noqa: N813

    kwargs = {"api_key": settings.langsmith_api_key.get_secret_value()}
    if settings.langsmith_endpoint:
        kwargs["api_url"] = settings.langsmith_endpoint
    address = _agent_address(settings)
    scrub = _make_scrubber(redact)
    # Scrub at the client too: LangChain's own Runnable spans nest under our traces and reuse
    # this client, but never pass through @traced's process_inputs. Without this, every
    # RunnableSequence/RunnableAssign span would carry the raw question and clause text.
    client = client_factory(**kwargs, hide_inputs=scrub, hide_outputs=scrub)
    auth_check(client)

    where = (
        f"{address['id']}/{address['environment'].lower()}"
        if address
        else settings.langsmith_project
    )
    _ACTIVE = _Tracing(
        client=client,
        project=settings.langsmith_project,
        address=address,
        tags=[f"release:{settings.release}"],
        metadata={
            "release": settings.release,
            "model": settings.anthropic_model,
            "retrieval_mode": settings.retrieval_mode,
            "reranker": settings.reranker,
            "pii_redaction": settings.pii_redaction,
        },
        scrub=scrub,
    )
    log.info("LangSmith tracing on: destination=%s release=%s", where, settings.release)
    return TracingStatus(True, where, settings.release, "auth ok")


def _agent_address(settings: Settings) -> dict | None:
    """LANGSMITH_AGENT_ID + LANGSMITH_AGENT_ENVIRONMENT -> an agent address, or None.

    Half an address (or an invalid one) is a startup error, not a silent fallback to a
    project nobody looks at.
    """
    agent, env = settings.langsmith_agent_id, settings.langsmith_agent_environment
    if not agent and not env:
        return None
    if not (agent and env):
        raise TracingConfigError(
            "Set both LANGSMITH_AGENT_ID and LANGSMITH_AGENT_ENVIRONMENT, or neither."
        )
    from langsmith import agent_address
    from langsmith.utils import LangSmithUserError

    try:
        return agent_address(agent, env)
    except LangSmithUserError as e:
        raise TracingConfigError(f"Invalid LangSmith agent address: {e}") from e


def auth_check(client: Any) -> None:
    """One cheap authenticated call; any failure is fatal."""
    try:
        next(iter(client.list_projects(limit=1)), None)
    except Exception as e:
        raise TracingConfigError(
            f"LangSmith auth check failed ({type(e).__name__}: {e}). Fix LANGSMITH_API_KEY / "
            "LANGSMITH_ENDPOINT or set LANGSMITH_TRACING=false."
        ) from e


def _make_scrubber(redact: Callable[[str], str] | None) -> Callable[[dict], dict]:
    def scrub_value(v):
        if isinstance(v, str):
            return redact(v) if redact else v
        if hasattr(v, "page_content") and hasattr(v, "metadata"):  # LangChain Document
            return scrub_value({"page_content": v.page_content, "metadata": v.metadata})
        if dataclasses.is_dataclass(v) and not isinstance(v, type):
            return scrub_value({f.name: getattr(v, f.name) for f in dataclasses.fields(v)})
        if isinstance(v, dict):
            return {k: scrub_value(x) for k, x in v.items()}
        if isinstance(v, list | tuple):
            return [scrub_value(x) for x in v]
        if isinstance(v, int | float | bool) or v is None:
            return v
        return f"<{type(v).__name__}>"  # objects (stores, clients) are never serialised

    def scrub(data: dict) -> dict:
        return {k: scrub_value(v) for k, v in data.items() if k != "self"}

    return scrub


def traced(name: str, run_type: str = "chain"):
    """Decorator: a LangSmith span when tracing is configured, otherwise a no-op."""

    def deco(fn):
        is_gen = inspect.isgeneratorfunction(fn)

        def make():
            from langsmith import traceable

            t = _ACTIVE
            dest = {"address": t.address} if t.address else {"project_name": t.project}
            return traceable(
                name=name,
                run_type=run_type,
                client=t.client,
                # Settings come from .env, not os.environ, so the SDK's own LANGSMITH_TRACING
                # check would see nothing and drop every span. Force it on explicitly.
                enabled=True,
                **dest,
                tags=t.tags,
                metadata=t.metadata,
                process_inputs=t.scrub,
                process_outputs=lambda out: t.scrub(
                    out if isinstance(out, dict) else {"output": out}
                ),
            )(fn)

        if is_gen:

            @functools.wraps(fn)
            def gen_wrapper(*args, **kwargs):
                if _ACTIVE is None:
                    yield from fn(*args, **kwargs)
                else:
                    yield from make()(*args, **kwargs)

            return gen_wrapper

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if _ACTIVE is None:
                return fn(*args, **kwargs)
            return make()(*args, **kwargs)

        return wrapper

    return deco


def is_enabled() -> bool:
    return _ACTIVE is not None


def flush() -> None:
    """Send any buffered spans (called on shutdown so the last requests aren't lost)."""
    if _ACTIVE is not None:
        try:
            _ACTIVE.client.flush()
        except Exception:  # pragma: no cover - best effort on shutdown
            log.warning("LangSmith flush failed", exc_info=True)
