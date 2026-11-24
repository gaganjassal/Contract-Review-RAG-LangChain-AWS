"""Tracing: fail loudly on bad config, tag releases, never ship PII to the tracing vendor."""

import pytest

from app.core import tracing
from tests.conftest import make_settings


class FakeClient:
    def __init__(self, ok=True, **kwargs):
        self.ok = ok
        self.kwargs = kwargs

    def list_projects(self, limit=1):
        if not self.ok:
            raise PermissionError("401 Unauthorized")
        return iter([])

    def flush(self):
        pass


@pytest.fixture(autouse=True)
def reset():
    yield
    tracing._ACTIVE = None


def test_off_by_default_and_decorator_is_a_passthrough():
    status = tracing.configure(make_settings())
    assert status.enabled is False and tracing.is_enabled() is False

    @tracing.traced("x")
    def add(a, b):
        return a + b

    assert add(2, 3) == 5


def test_tracing_on_without_a_key_refuses_to_start():
    with pytest.raises(tracing.TracingConfigError, match="LANGSMITH_API_KEY is not set"):
        tracing.configure(make_settings(langsmith_tracing=True))


def test_a_rejected_key_refuses_to_start():
    s = make_settings(langsmith_tracing=True, langsmith_api_key="lsv2_bad")
    with pytest.raises(tracing.TracingConfigError, match="auth check failed"):
        tracing.configure(s, client_factory=lambda **kw: FakeClient(ok=False, **kw))


def test_valid_config_tags_the_release():
    s = make_settings(langsmith_tracing=True, langsmith_api_key="lsv2_ok", release="abc1234")
    status = tracing.configure(s, client_factory=lambda **kw: FakeClient(**kw))
    assert status.enabled and status.release == "abc1234"
    assert tracing._ACTIVE.tags == ["release:abc1234"]
    assert tracing._ACTIVE.metadata["release"] == "abc1234"


def test_agent_address_sets_the_destination():
    s = make_settings(
        langsmith_tracing=True,
        langsmith_api_key="lsv2_ok",
        langsmith_agent_id="contractreview",
        langsmith_agent_environment="Local",
    )
    status = tracing.configure(s, client_factory=lambda **kw: FakeClient(**kw))
    assert status.project == "contractreview/local"
    assert tracing._ACTIVE.address == {
        "kind": "AGENT",
        "id": "contractreview",
        "environment": "LOCAL",
    }


@pytest.mark.parametrize(
    "agent,env,match",
    [
        ("contractreview", None, "both"),
        (None, "local", "both"),
        ("contractreview", "prod", "Invalid"),
        ("Contract_Review", "local", "Invalid"),
    ],
)
def test_a_bad_agent_address_refuses_to_start(agent, env, match):
    s = make_settings(
        langsmith_tracing=True,
        langsmith_api_key="lsv2_ok",
        langsmith_agent_id=agent,
        langsmith_agent_environment=env,
    )
    with pytest.raises(tracing.TracingConfigError, match=match):
        tracing.configure(s, client_factory=lambda **kw: FakeClient(**kw))


def test_spans_are_forced_on_without_the_env_var(monkeypatch):
    """Settings come from .env, so LANGSMITH_TRACING may be absent from os.environ; the SDK
    would then drop every span. The decorator must pass enabled=True."""
    import langsmith

    monkeypatch.delenv("LANGSMITH_TRACING", raising=False)
    monkeypatch.delenv("LANGCHAIN_TRACING_V2", raising=False)
    seen = {}

    def fake_traceable(**kw):
        seen.update(kw)
        return lambda fn: fn

    monkeypatch.setattr(langsmith, "traceable", fake_traceable)
    s = make_settings(langsmith_tracing=True, langsmith_api_key="lsv2_ok")
    tracing.configure(s, client_factory=lambda **kw: FakeClient(**kw))

    @tracing.traced("x")
    def add(a, b):
        return a + b

    assert add(2, 3) == 5
    assert seen["enabled"] is True and seen["project_name"] == "contractreview"


def test_the_client_scrubs_every_span_including_langchain_ones():
    """LangChain Runnable spans reuse our client but skip @traced; the client must scrub too."""
    s = make_settings(langsmith_tracing=True, langsmith_api_key="lsv2_ok")
    tracing.configure(
        s,
        redact=lambda t: t.replace("Helena Brandt", "[PERSON_X]"),
        client_factory=lambda **kw: FakeClient(**kw),
    )
    kw = tracing._ACTIVE.client.kwargs
    assert kw["hide_inputs"]({"question": "Did Helena Brandt sign?"}) == {
        "question": "Did [PERSON_X] sign?"
    }
    assert kw["hide_outputs"]({"vendor": "Helena Brandt"}) == {"vendor": "[PERSON_X]"}


def test_trace_payloads_are_scrubbed():
    scrub = tracing._make_scrubber(lambda s: s.replace("Helena Brandt", "[PERSON_X]"))
    out = scrub(
        {"self": object(), "question": "Did Helena Brandt sign?", "k": 5, "store": object()}
    )
    assert out == {"question": "Did [PERSON_X] sign?", "k": 5, "store": "<object>"}
