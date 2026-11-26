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


# List prices (USD per million tokens; 5-minute cache writes = 1.25x input, reads per model).
# Haiku 5.5's rate is for prompts up to 100K tokens - every prompt here is far below that.
MODEL_PRICES: dict[str, Prices] = {
    "claude-opus-5-5": Prices(4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": Prices(2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": Prices(0.10, 0.50, 0.01, 0.125),
}
_warned: set[str] = set()


def prices_for(model: str | None, default: Prices) -> Prices:
    """Prices for `model` (an id like "claude-haiku-5-5", optionally with a date suffix).
    Unknown models fall back to `default` with a one-time warning, so a new model id shows
    up as an estimate rather than as zero cost."""
    if model:
        model = model.rsplit("anthropic.", 1)[-1]  # Bedrock IDs: anthropic.claude-...
        for prefix, p in MODEL_PRICES.items():
            if model.startswith(prefix):
                return p
        if model not in _warned:
            _warned.add(model)
            log.warning("no list price for model %s; estimating at the default rates", model)
    return default


def total_tokens(u: Usage) -> int:
    return (
        u.input_tokens + u.output_tokens + u.cache_read_input_tokens + u.cache_creation_input_tokens
    )


class TokenMeter:
    """Thread-safe: the eval runs questions in parallel through one meter."""

    def __init__(
        self, budget: int | None = None, prices: Prices | None = None, label: str = "run"
    ) -> None:
        """prices: force one price list for every call (otherwise each call is priced at
        its own model's list price, falling back to Opus rates when the model is unknown)."""
        self.budget = budget
        self.fixed_prices = prices
        self.prices = prices or Prices()
        self.label = label
        self._lock = threading.Lock()
        self._total = Usage()
        self._usd = 0.0
        self._by_task: dict[str, Usage] = {}
        self._usd_by_task: dict[str, float] = {}
        self._by_model: dict[str, Usage] = {}
        self._usd_by_model: dict[str, float] = {}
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

    def record(self, task: str, usage: Usage, model: str | None = None) -> None:
        price = self.fixed_prices or prices_for(model, self.prices)
        usd = price.cost(usage)
        name = model or "unknown"
        with self._lock:
            self._total.add(usage)
            self._usd += usd
            self._by_task.setdefault(task, Usage()).add(usage)
            self._usd_by_task[task] = self._usd_by_task.get(task, 0.0) + usd
            self._by_model.setdefault(name, Usage()).add(usage)
            self._usd_by_model[name] = self._usd_by_model.get(name, 0.0) + usd
            spent = total_tokens(self._total)
        log.info(
            "tokens %s task=%s model=%s +%s total=%s%s",
            self.label,
            task,
            name,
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
    def usd(self) -> float:
        """Estimated USD so far, each call at its own model's list price."""
        with self._lock:
            return self._usd

    @property
    def exceeded(self) -> bool:
        return self.blocked_calls > 0

    def snapshot(self) -> dict:
        with self._lock:
            total = Usage().add(self._total)
            usd = self._usd
            by_task = {k: (Usage().add(v), self._usd_by_task[k]) for k, v in self._by_task.items()}
            by_model = {
                k: (Usage().add(v), self._usd_by_model[k]) for k, v in self._by_model.items()
            }
            blocked = self.blocked_calls

        def row(u: Usage, cost: float) -> dict:
            return {**u.as_dict(), "tokens": total_tokens(u), "usd": round(cost, 4)}

        def rows(d: dict) -> dict:
            ordered = sorted(d.items(), key=lambda kv: -total_tokens(kv[1][0]))
            return {k: row(u, c) for k, (u, c) in ordered}

        return {
            "budget": self.budget,
            "budget_reached": blocked > 0,
            "blocked_calls": blocked,
            "total": row(total, usd),
            "by_task": rows(by_task),
            "by_model": rows(by_model),
        }


def diff(after: Usage, before: Usage) -> Usage:
    return Usage(
        **{k: getattr(after, k) - getattr(before, k) for k in Usage().as_dict()},
    )
