"""AWS-side providers without AWS: Cognito token checks, S3 files, Titan embeddings, the Bedrock
fallback, LangSmith usage reporting and the cache TTL setting (fakes stand in for each client)."""

import io
import json
import time
from types import SimpleNamespace

import pytest

from app.agents.prompts import build_system
from app.core import llm as llm_mod
from app.core.auth import AuthError, CognitoVerifier
from app.core.config import Settings
from app.core.embeddings import BedrockTitanEmbeddings
from app.core.llm import AnthropicLLM, Usage, with_history_marker
from app.services.files import S3FileStore


def settings(**kw) -> Settings:
    return Settings(_env_file=None, anthropic_api_key="test-key", **kw)


# ---------------------------------------------------------------------- Cognito ID tokens
POOL = "us-east-1_TestPool1"
CLIENT = "client123"
ISS = f"https://cognito-idp.us-east-1.amazonaws.com/{POOL}"


@pytest.fixture(scope="module")
def keys():
    from cryptography.hazmat.primitives.asymmetric import rsa

    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private, private.public_key()


@pytest.fixture
def verifier(keys):
    v = CognitoVerifier(
        settings(cognito_user_pool_id=POOL, cognito_client_id=CLIENT, auth_mode="cognito")
    )
    v._jwks = SimpleNamespace(get_signing_key_from_jwt=lambda _t: SimpleNamespace(key=keys[1]))
    return v


def token(keys, **overrides) -> str:
    import jwt

    now = int(time.time())
    claims = {
        "sub": "u-1",
        "email": "Alice@Corvane.test",
        "cognito:groups": ["contract-editors"],
        "token_use": "id",
        "aud": CLIENT,
        "iss": ISS,
        "iat": now,
        "exp": now + 600,
    }
    claims.update(overrides)
    return jwt.encode(claims, keys[0], algorithm="RS256")


def test_a_valid_id_token_becomes_a_principal(verifier, keys):
    p = verifier.verify(token(keys))
    assert p.email == "alice@corvane.test" and p.is_editor and not p.local


@pytest.mark.parametrize(
    "override",
    [
        {"token_use": "access"},  # access tokens carry no email
        {"aud": "another-app"},
        {"iss": "https://evil.example.com"},
        {"exp": int(time.time()) - 10},
        {"email": None},
    ],
)
def test_wrong_tokens_are_rejected(verifier, keys, override):
    with pytest.raises(AuthError):
        verifier.verify(token(keys, **override))


def test_a_token_signed_by_another_key_is_rejected(verifier):
    from cryptography.hazmat.primitives.asymmetric import rsa

    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(AuthError):
        verifier.verify(token((other, other.public_key())))


def test_cognito_mode_needs_its_pool_settings():
    with pytest.raises(ValueError):
        CognitoVerifier(settings(auth_mode="cognito"))


# ---------------------------------------------------------------------- S3 file store
class FakeS3:
    def __init__(self):
        self.objects: dict[str, tuple[bytes, str]] = {}

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[Key] = (Body, ContentType)

    def list_objects_v2(self, Bucket, Prefix, **_):
        keys = sorted(k for k in self.objects if k.startswith(Prefix))
        return {"Contents": [{"Key": k} for k in keys], "IsTruncated": False}

    def get_object(self, Bucket, Key):
        body, ctype = self.objects[Key]
        return {"Body": io.BytesIO(body), "ContentType": ctype}

    def delete_objects(self, Bucket, Delete):
        for o in Delete["Objects"]:
            self.objects.pop(o["Key"], None)


def test_s3_store_keeps_one_file_per_version_and_deletes_by_contract():
    s3 = FakeS3()
    files = S3FileStore("docs", client=s3)
    files.put("MSA-1", 1, "msa.pdf", "application/pdf", b"%PDF v1")
    files.put("MSA-1", 1, "msa-fixed.pdf", "application/pdf", b"%PDF v1b")  # re-upload replaces
    files.put("MSA-1", 2, "amd.md", "text/markdown", b"# amendment")
    assert files.get("MSA-1", 1) == {
        "filename": "msa-fixed.pdf",
        "content_type": "application/pdf",
        "data": b"%PDF v1b",
    }
    assert sorted(s3.objects) == ["contracts/MSA-1/v1/msa-fixed.pdf", "contracts/MSA-1/v2/amd.md"]
    files.delete_contract("MSA-1")
    assert s3.objects == {} and files.get("MSA-1", 2) is None


# ---------------------------------------------------------------------- Titan embeddings
class FakeBedrockRuntime:
    def __init__(self):
        self.calls = []

    def invoke_model(self, modelId, body, contentType, accept):
        req = json.loads(body)
        self.calls.append((modelId, req))
        vec = [0.0] * req["dimensions"]
        vec[len(req["inputText"]) % req["dimensions"]] = 1.0
        return {"body": io.BytesIO(json.dumps({"embedding": vec}).encode())}


def test_titan_embeds_each_text_at_the_configured_dimension():
    rt = FakeBedrockRuntime()
    emb = BedrockTitanEmbeddings(settings(embedding_dim=1024), client=rt)
    vectors = emb.embed_documents(["a", "bb", "ccc"])
    assert [len(v) for v in vectors] == [1024, 1024, 1024]
    assert vectors[1][2] == 1.0  # order preserved across the thread pool
    model, req = rt.calls[0]
    assert model == "amazon.titan-embed-text-v2:0" and req["normalize"] is True


def test_titan_rejects_an_unsupported_dimension():
    with pytest.raises(ValueError, match="1024"):
        BedrockTitanEmbeddings(settings(embedding_dim=1536), client=FakeBedrockRuntime())


# ---------------------------------------------------------------------- Bedrock fallback
class _Messages:
    def __init__(self, fail: Exception | None = None):
        self.fail = fail
        self.requests: list[dict] = []

    def create(self, **kw):
        self.requests.append(kw)
        if self.fail:
            raise self.fail
        usage = SimpleNamespace(
            input_tokens=10,
            output_tokens=5,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        )
        block = SimpleNamespace(type="text", text='{"ok": true}')
        return SimpleNamespace(
            usage=usage, content=[block], stop_reason="end_turn", model=kw["model"]
        )


def _llm(fallback: bool, error: Exception):
    llm = AnthropicLLM(settings(bedrock_fallback=fallback))
    primary, bedrock = _Messages(fail=error), _Messages()
    llm._client = SimpleNamespace(beta=SimpleNamespace(messages=primary))
    llm._bedrock_client = SimpleNamespace(beta=SimpleNamespace(messages=bedrock))
    return llm, primary, bedrock


def _outage():
    import anthropic
    import httpx

    return anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))


def test_an_outage_retries_the_same_call_on_bedrock():
    llm, primary, bedrock = _llm(True, _outage())
    assert llm.generate_json("sys", "q", {}, task="decompose") == {"ok": True}
    (req,) = bedrock.requests
    assert req["model"] == "anthropic.claude-haiku-5-5"
    assert "fallbacks" not in req and "betas" not in req
    assert req["messages"] == primary.requests[0]["messages"]


def test_without_the_setting_an_outage_is_raised():
    import anthropic

    llm, _, bedrock = _llm(False, _outage())
    with pytest.raises(anthropic.APIConnectionError):
        llm.generate_json("sys", "q", {}, task="decompose")
    assert bedrock.requests == []


def test_a_timeout_falls_back_to_bedrock():
    import anthropic
    import httpx

    timeout = anthropic.APITimeoutError(request=httpx.Request("POST", "https://api.anthropic.com"))
    llm, _, bedrock = _llm(True, timeout)
    assert llm.generate_json("sys", "q", {}, task="decompose") == {"ok": True}
    assert len(bedrock.requests) == 1


def test_both_clients_get_the_timeout_and_retry_limits():
    s = settings(
        bedrock_fallback=True,
        anthropic_timeout_seconds=45,
        anthropic_connect_timeout_seconds=3,
        anthropic_max_retries=1,
    )
    llm = AnthropicLLM(s)
    for client in (llm._client, llm._bedrock()):
        assert client.timeout.read == 45 and client.timeout.connect == 3
        assert client.max_retries == 1


def test_the_default_limits_replace_the_sdk_10_minute_wait():
    llm = AnthropicLLM(settings())
    assert llm._client.timeout.read == 120 and llm._client.timeout.connect == 10
    assert llm._client.max_retries == 2


def test_a_hung_server_times_out_instead_of_waiting_10_minutes():
    """A local server that accepts the request and never answers: the real client gives up
    after the configured timeout and raises the error that triggers the Bedrock fallback."""
    import socket
    import threading

    import anthropic

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    held: list[socket.socket] = []
    threading.Thread(target=lambda: held.append(server.accept()[0]), daemon=True).start()

    llm = AnthropicLLM(settings(anthropic_timeout_seconds=0.5, anthropic_max_retries=0))
    llm._client = llm._client.with_options(base_url=f"http://127.0.0.1:{server.getsockname()[1]}")
    started = time.monotonic()
    with pytest.raises(anthropic.APITimeoutError):
        llm.generate_json("sys", "q", {}, task="decompose")
    assert time.monotonic() - started < 5
    assert llm._should_fall_back(anthropic.APITimeoutError(request=None)) is False  # setting off
    for s in held + [server]:
        s.close()


def test_limits_reject_nonsense_values():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        settings(anthropic_timeout_seconds=0)
    with pytest.raises(ValidationError):
        settings(anthropic_max_retries=-1)


def test_a_bad_request_is_never_retried_on_bedrock():
    import anthropic
    import httpx

    bad = anthropic.BadRequestError(
        "bad", response=httpx.Response(400, request=httpx.Request("POST", "https://x")), body=None
    )
    llm, _, bedrock = _llm(True, bad)
    with pytest.raises(anthropic.BadRequestError):
        llm.generate_json("sys", "q", {}, task="decompose")
    assert bedrock.requests == []


# ---------------------------------------------------------------------- LangSmith usage
def test_usage_and_cost_are_attached_to_the_llm_span(monkeypatch):
    from app.core import tracing

    captured = {}
    run = SimpleNamespace(set=lambda **kw: captured.update(kw))
    monkeypatch.setattr(tracing, "is_enabled", lambda: True)
    import langsmith.run_helpers as rh

    monkeypatch.setattr(rh, "get_current_run_tree", lambda: run)
    u = Usage(
        input_tokens=1000,
        output_tokens=200,
        cache_read_input_tokens=10_000,
        cache_creation_input_tokens=500,
        calls=1,
    )
    llm_mod._report_usage("claude-sonnet-5-5", u)
    meta = captured["usage_metadata"]
    assert meta["input_tokens"] == 11_500  # all input, cache included
    assert meta["input_token_details"] == {"cache_read": 10_000, "cache_creation": 500}
    # Sonnet: 1000 x $2 + 10000 x $0.10 + 500 x $2.50 per million; 200 out x $10
    assert meta["input_cost"] == pytest.approx(0.00425)
    assert meta["output_cost"] == pytest.approx(0.002)
    assert captured["metadata"] == {
        "ls_provider": "anthropic",
        "ls_model_name": "claude-sonnet-5-5",
    }


def test_usage_reporting_is_a_no_op_without_tracing(monkeypatch):
    from app.core import tracing

    monkeypatch.setattr(tracing, "is_enabled", lambda: False)
    llm_mod._report_usage("claude-sonnet-5-5", Usage(input_tokens=1, calls=1))  # no error


# ---------------------------------------------------------------------- database URL on AWS
def test_the_database_url_is_built_from_the_rds_secret_parts():
    s = Settings(
        _env_file=None,
        db_host="db.internal",
        db_user="contractreview",
        db_password="p@ss/w:rd?#",  # RDS-generated passwords contain URL-special characters
    )
    assert s.database_url == (
        "postgresql://contractreview:p%40ss%2Fw%3Ard%3F%23@db.internal:5432/contractreview"
        "?sslmode=require"
    )


def test_database_url_wins_when_no_parts_are_given():
    assert Settings(_env_file=None, database_url="postgresql://x@y/z").database_url == (
        "postgresql://x@y/z"
    )


# ---------------------------------------------------------------------- cache TTL
def test_the_default_ttl_sends_the_same_bytes_as_before():
    assert build_system("playbook")[-1]["cache_control"] == {"type": "ephemeral"}


def test_a_one_hour_ttl_reaches_both_markers():
    assert build_system("playbook", "1h")[-1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    last = with_history_marker([{"role": "user", "content": "Q"}], "1h")[-1]["content"][-1]
    assert last["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
