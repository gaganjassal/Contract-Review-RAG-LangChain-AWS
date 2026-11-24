"""Token accounting and a hard token cap for a batch of Claude calls (e.g. one eval run).

Every call made through a metered LLM is recorded by task ("answer", "verify_claims",
"judge_answer", ...). Before each call the meter checks the budget; once the tokens spent reach
it, the next call raises `TokenBudgetExceeded` instead of reaching the API.

What counts towards the cap: every token the API processed - input + output + cache reads +
cache writes. Cache reads are cheap but not free, and a cap that ignored them would let a long
run grow unnoticed.

The cap is checked *before* a call, and a call's size is only known after it, so a run can
overshoot by at most one call per worker thread (one call is typically 5-15k tokens here).
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

from app.core.llm import Usage

log = logging.getLogger(__name__)


class TokenBudgetExceeded(RuntimeError):
    """Raised before a call when the meter's token budget is already spent."""


@dataclass(frozen=True)
class Prices:
    """USD per million tokens (defaults: Claude Opus 5.5 list prices, 5-minute cache writes)."""

    input: float = 4.00
    output: float = 20.00
    cache_read: float = 0.20
    cache_write: float = 5.00

    def cost(self, u: Usage) -> float:
        return (
            u.input_tokens * self.input
            + u.output_tokens * self.output
            + u.cache_read_input_tokens * self.cache_read
            + u.cache_creation_input_tokens * self.cache_write
        ) / 1_000_000


def total_tokens(u: Usage) -> int:
    return (
        u.input_tokens + u.output_tokens + u.cache_read_input_tokens + u.cache_creation_input_tokens
    )


class TokenMeter:
    """Thread-safe: the eval runs questions in parallel through one meter."""

    def __init__(
        self, budget: int | None = None, prices: Prices | None = None, label: str = "run"
    ) -> None:
        self.budget = budget
        self.prices = prices or Prices()
        self.label = label
        self._lock = threading.Lock()
        self._total = Usage()
        self._by_task: dict[str, Usage] = {}
        self.blocked_calls = 0  # calls refused because the budget was spent

    # ---------------------------------------------------------------- called by the LLM client
    def check(self, task: str) -> None:
        with self._lock:
            if self.budget is not None and total_tokens(self._total) >= self.budget:
                self.blocked_calls += 1
                raise TokenBudgetExceeded(
                    f"token budget of {self.budget:,} reached ({total_tokens(self._total):,} "
                    f"used) - refusing '{task}' call"
                )

    def record(self, task: str, usage: Usage) -> None:
        with self._lock:
            self._total.add(usage)
            self._by_task.setdefault(task, Usage()).add(usage)
            spent = total_tokens(self._total)
        log.info(
            "tokens %s task=%s +%s total=%s%s",
            self.label,
            task,
            total_tokens(usage),
            f"{spent:,}",
            f"/{self.budget:,}" if self.budget else "",
        )

    # ---------------------------------------------------------------- reading
    @property
    def total(self) -> Usage:
        with self._lock:
            return Usage().add(self._total)

    @property
    def exceeded(self) -> bool:
        return self.blocked_calls > 0

    def snapshot(self) -> dict:
        with self._lock:
            total = Usage().add(self._total)
            by_task = {k: Usage().add(v) for k, v in self._by_task.items()}
            blocked = self.blocked_calls

        def row(u: Usage) -> dict:
            return {**u.as_dict(), "tokens": total_tokens(u), "usd": round(self.prices.cost(u), 4)}

        return {
            "budget": self.budget,
            "budget_reached": blocked > 0,
            "blocked_calls": blocked,
            "total": row(total),
            "by_task": {
                k: row(v) for k, v in sorted(by_task.items(), key=lambda kv: -total_tokens(kv[1]))
            },
        }


def diff(after: Usage, before: Usage) -> Usage:
    return Usage(
        **{k: getattr(after, k) - getattr(before, k) for k in Usage().as_dict()},
    )
