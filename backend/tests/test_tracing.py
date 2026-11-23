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


def test_trace_payloads_are_scrubbed():
    scrub = tracing._make_scrubber(lambda s: s.replace("Helena Brandt", "[PERSON_X]"))
    out = scrub(
        {"self": object(), "question": "Did Helena Brandt sign?", "k": 5, "store": object()}
    )
    assert out == {"question": "Did [PERSON_X] sign?", "k": 5, "store": "<object>"}
