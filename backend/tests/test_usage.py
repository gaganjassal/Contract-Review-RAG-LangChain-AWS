"""Token metering and the per-run token cap (no API calls)."""

from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.llm import (
    AnthropicLLM,
    FakeLLM,
    RedactingLLM,
    Usage,
    with_history_marker,
    with_meter,
)
from app.core.usage import Prices, TokenBudgetExceeded, TokenMeter, total_tokens

CALL = Usage(input_tokens=1000, output_tokens=200, cache_read_input_tokens=3000, calls=1)


def test_meter_totals_by_task_and_estimates_cost():
    m = TokenMeter()
    m.record("answer", CALL)
    m.record("answer", CALL)
    m.record("judge_answer", Usage(input_tokens=500, output_tokens=50, calls=1))
    snap = m.snapshot()
    assert snap["total"]["calls"] == 3
    assert snap["total"]["tokens"] == 2 * 4200 + 550
    assert list(snap["by_task"]) == ["answer", "judge_answer"]  # biggest first
    # Opus 5.5 list prices: 1000 in x $4 + 200 out x $20 + 3000 cache read x $0.20 per million
    assert Prices().cost(CALL) == pytest.approx((4000 + 4000 + 600) / 1_000_000)


def test_cap_blocks_the_next_call_once_reached():
    m = TokenMeter(budget=5000)
    m.check("answer")
    m.record("answer", CALL)  # 4,200 used: still under
    m.check("answer")
    m.record("answer", CALL)  # 8,400: over (one call of overshoot, by design)
    with pytest.raises(TokenBudgetExceeded):
        m.check("answer")
    snap = m.snapshot()
    assert snap["budget_reached"] and snap["blocked_calls"] == 1


def test_fake_llm_counts_every_call_including_json_helpers():
    m = TokenMeter()
    llm = with_meter(FakeLLM(usage_per_call=CALL), m)
    llm.generate("sys", "q")
    llm.generate_json("sys", "q", {}, task="verify_claims")
    list(llm.converse_stream("sys", [{"role": "user", "content": "hi"}], memory=None))
    assert set(m.snapshot()["by_task"]) == {"answer", "verify_claims", "chat"}
    assert total_tokens(m.total) == 3 * 4200


def test_metering_a_client_does_not_change_the_original():
    base = FakeLLM(usage_per_call=CALL)
    m = TokenMeter()
    metered = with_meter(base, m)
    base.generate("sys", "q")
    assert m.total.calls == 0
    metered.generate("sys", "q")
    assert m.total.calls == 1


class _Redactor:
    def redact(self, t):
        return t

    def restore(self, t):
        return t

    def restore_obj(self, o):
        return o


def test_redacting_wrapper_passes_the_meter_through():
    m = TokenMeter(budget=1)
    llm = with_meter(RedactingLLM(FakeLLM(usage_per_call=CALL), _Redactor()), m)
    llm.generate("sys", "q")
    with pytest.raises(TokenBudgetExceeded):
        llm.generate("sys", "q")


class _FakeMessages:
    def __init__(self):
        self.calls = 0
        self.requests: list[dict] = []

    def create(self, **kw):
        self.calls += 1
        self.requests.append(kw)
        usage = SimpleNamespace(
            input_tokens=900,
            output_tokens=100,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        )
        block = SimpleNamespace(type="text", text='{"ok": true}')
        return SimpleNamespace(
            usage=usage, content=[block], stop_reason="end_turn", model=kw["model"]
        )


def test_anthropic_client_stops_before_calling_the_api_when_over_budget():
    llm = AnthropicLLM(Settings(_env_file=None, anthropic_api_key="test-key"))
    messages = _FakeMessages()
    llm._client = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    m = TokenMeter(budget=1500)
    metered = llm.with_meter(m)
    metered.generate_json("sys", "q", {}, task="decompose")
    metered.generate_json("sys", "q", {}, task="decompose")  # 1,000 used: allowed
    with pytest.raises(TokenBudgetExceeded):
        metered.generate_json("sys", "q", {}, task="decompose")
    assert messages.calls == 2  # the third request never left the process
    assert m.snapshot()["by_task"]["decompose"]["tokens"] == 2000


# ------------------------------------------------------------------ model per task
def _client(**settings):
    llm = AnthropicLLM(Settings(_env_file=None, anthropic_api_key="test-key", **settings))
    messages = _FakeMessages()
    llm._client = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    return llm, messages


def test_each_task_goes_to_its_tier_by_default():
    s = Settings(_env_file=None)
    assert s.model_for("answer") == "claude-sonnet-5-5"
    assert s.model_for("chat") == "claude-sonnet-5-5"
    assert s.model_for("revise") == "claude-sonnet-5-5"
    for task in ("classify_skill", "decompose", "extract_claims"):
        assert s.model_for(task) == "claude-haiku-5-5"
    for task in ("verify_claims", "judge_answer", "judge_relevancy", "optimize_skill"):
        assert s.model_for(task) == "claude-opus-5-5"
    assert s.model_for("some_new_task") == "claude-sonnet-5-5"  # unknown -> answer model


def test_tiers_and_single_tasks_can_be_overridden():
    s = Settings(
        _env_file=None,
        anthropic_model="claude-opus-5-5",
        anthropic_helper_model="claude-sonnet-5-5",
        anthropic_task_models={"decompose": "claude-opus-5-5", "contextualize": "claude-haiku-5-5"},
    )
    assert s.model_for("answer") == "claude-opus-5-5"
    assert s.model_for("classify_skill") == "claude-sonnet-5-5"  # tier override
    assert s.model_for("decompose") == "claude-opus-5-5"  # task override beats the tier
    assert s.model_for("contextualize") == "claude-haiku-5-5"


def test_task_overrides_load_from_json_in_the_environment(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_TASK_MODELS", '{"answer": "claude-opus-5-5"}')
    assert Settings(_env_file=None).model_for("answer") == "claude-opus-5-5"


def test_requests_use_the_task_model_and_haiku_skips_the_fallback():
    llm, messages = _client()
    llm.generate_json("sys", "q", {}, task="extract_claims")
    llm.generate_json("sys", "q", {}, task="verify_claims")
    llm.generate("sys", "q", task="answer")
    haiku, opus, sonnet = messages.requests
    assert haiku["model"] == "claude-haiku-5-5"
    assert "fallbacks" not in haiku and "betas" not in haiku  # Haiku has no server fallback
    assert opus["model"] == "claude-opus-5-5" and opus["fallbacks"] == "default"
    assert sonnet["model"] == "claude-sonnet-5-5" and sonnet["fallbacks"] == "default"


def test_each_call_is_priced_at_its_own_model():
    llm, _ = _client()
    m = TokenMeter()
    metered = llm.with_meter(m)
    metered.generate_json("sys", "q", {}, task="extract_claims")  # Haiku 900 in / 100 out
    metered.generate_json("sys", "q", {}, task="verify_claims")  # Opus 900 in / 100 out
    snap = m.snapshot()
    haiku = (900 * 0.10 + 100 * 0.50) / 1_000_000
    opus = (900 * 4.00 + 100 * 20.00) / 1_000_000
    assert snap["by_model"]["claude-haiku-5-5"]["usd"] == pytest.approx(haiku, abs=1e-4)
    assert snap["by_model"]["claude-opus-5-5"]["usd"] == pytest.approx(opus, abs=1e-4)
    assert m.usd == pytest.approx(haiku + opus)


# ------------------------------------------------------------------ chat history caching
def _history():
    return [
        {"role": "user", "content": "Q1"},
        {"role": "assistant", "content": [{"type": "text", "text": "A1"}]},
        {"role": "user", "content": "Q2"},
    ]


def test_history_marker_sits_on_the_newest_block_only():
    sent = with_history_marker(_history())
    marked = [b for m in sent for b in m["content"] if "cache_control" in b]
    assert marked == [{"type": "text", "text": "Q2", "cache_control": {"type": "ephemeral"}}]


def test_history_marker_never_changes_the_stored_history():
    history = _history()
    before = repr(history)
    with_history_marker(history)
    assert repr(history) == before  # append-only: the stored bytes stay as they were


def test_earlier_turns_are_sent_identically_on_the_next_request():
    """The cache only matches an unchanged prefix: turn 1 must look the same in request 2."""
    first = with_history_marker(_history())
    second = with_history_marker(
        [
            *_history(),
            {"role": "assistant", "content": [{"type": "text", "text": "A2"}]},
            {"role": "user", "content": "Q3"},
        ]
    )

    def strip(msgs):
        return [
            {
                **m,
                "content": [
                    {k: v for k, v in b.items() if k != "cache_control"} for b in m["content"]
                ],
            }
            for m in msgs
        ]

    assert strip(second)[:3] == strip(first)  # same blocks, only the marker moved


def test_tool_results_get_the_marker_inside_a_turn():
    history = [
        *_history(),
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1"}]},
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "notes"}],
        },
    ]
    last = with_history_marker(history)[-1]["content"][-1]
    assert last["type"] == "tool_result" and last["cache_control"] == {"type": "ephemeral"}


def test_unknown_models_are_estimated_at_the_default_rates():
    m = TokenMeter()
    m.record("answer", CALL, model="claude-future-9")
    assert m.usd == pytest.approx(Prices().cost(CALL))
