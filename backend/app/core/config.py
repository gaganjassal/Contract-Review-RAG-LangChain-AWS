"""Typed settings loaded from environment variables / .env (see .env.example)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]

Effort = Literal["low", "medium", "high", "xhigh", "max"]

# Which Claude calls go to which model tier (task names as passed to the LLM client).
HELPER_TASKS = frozenset({"classify_skill", "decompose", "extract_claims"})
STRONG_TASKS = frozenset({"verify_claims", "judge_answer", "judge_relevancy", "optimize_skill"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = "postgresql://contractreview:contractreview@localhost:5432/contractreview"
    # Alternative to DATABASE_URL, used on AWS: ECS injects the RDS-managed secret's username and
    # password as separate variables, so the URL is assembled here (password URL-encoded).
    db_host: str | None = None
    db_port: int = 5432
    db_name: str = "contractreview"
    db_user: str | None = None
    db_password: SecretStr | None = None

    # --- API keys -----------------------------------------------------------------------------
    # Read from the environment *or* .env and handed to the SDK clients explicitly (the SDKs
    # themselves only look at OS environment variables, which .env does not set). SecretStr keeps
    # them out of logs and reprs. Unset -> the SDKs fall back to their own credential lookup.
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None

    # --- Generation ---------------------------------------------------------------------------
    llm_provider: Literal["anthropic", "fake"] = "anthropic"
    # Model per task (see `model_for`): answers on Sonnet, simple helpers on Haiku, and the
    # checks that grade other calls (CoVe verifier, eval judges) on the strongest model.
    anthropic_model: str = "claude-sonnet-5-5"  # answers, chat turns, revisions, everything else
    anthropic_helper_model: str = "claude-haiku-5-5"  # HELPER_TASKS
    anthropic_strong_model: str = "claude-opus-5-5"  # STRONG_TASKS
    # Per-task overrides, highest precedence. In .env as JSON:
    #   ANTHROPIC_TASK_MODELS={"contextualize": "claude-haiku-5-5", "answer": "claude-opus-5-5"}
    anthropic_task_models: dict[str, str] = {}
    anthropic_effort: Effort = "medium"  # final answers
    anthropic_helper_effort: Effort = "low"  # rewrites, query generation, claim checks
    anthropic_max_tokens: int = 16000
    # Limits on every Claude call (Anthropic API and the Bedrock fallback). Without them the SDK
    # waits up to 10 minutes per attempt. The timeout is per attempt; for a streamed chat turn it
    # is the longest wait for the next chunk. Retries cover connection errors, 408/409/429 and 5xx
    # with backoff; once they are used up, an outage falls back to Bedrock (BEDROCK_FALLBACK).
    anthropic_timeout_seconds: float = Field(default=120.0, gt=0)
    anthropic_connect_timeout_seconds: float = Field(default=10.0, gt=0)
    anthropic_max_retries: int = Field(default=2, ge=0, le=5)
    playbook_path: Path = REPO_ROOT / "data" / "playbook.md"
    golden_path: Path = REPO_ROOT / "data" / "eval" / "golden.json"
    # Hard cap on Claude tokens (input + output + cache) per evaluation run; 0 = no cap.
    eval_max_tokens: int = 2_000_000

    # --- Embeddings ---------------------------------------------------------------------------
    # openai | bedrock (Titan v2, stays inside AWS) | hashing (offline). The dimension is part of
    # the table schema: Titan v2 supports 256, 512 or 1024 (use EMBEDDING_DIM=1024 with bedrock).
    embeddings_provider: Literal["openai", "bedrock", "hashing"] = "openai"
    openai_embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536

    # --- Retrieval ----------------------------------------------------------------------------
    retrieval_mode: Literal["vector", "hybrid"] = "hybrid"
    retrieval_k: int = 5  # chunks handed to the model
    retrieval_fetch_k: int = 20  # candidates per retriever before fusion / rerank
    # Equal weights: with unequal ones a chunk only BM25 finds can never outrank the other
    # retriever's top ~30, so an exact identifier match gets buried (measured, see README).
    bm25_weight: float = 0.5
    vector_weight: float = 0.5
    rrf_k: int = 60  # Reciprocal Rank Fusion constant
    reranker: Literal["cross_encoder", "none"] = "cross_encoder"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    parent_expansion: bool = True  # hand the model the whole clause, not a fragment
    multi_query: bool = False  # extra LLM call: paraphrase the question 3 ways
    min_relevance: float = 0.25
    chunk_size: int = 900
    chunk_overlap: int = 120

    # --- Privacy ------------------------------------------------------------------------------
    pii_redaction: bool = True  # names, emails, phones -> tokens before any LLM call
    # HMAC key for PII tokens, so a token can't be reversed by guessing names. Set a real secret
    # outside local development (Phase 4: AWS Secrets Manager).
    pii_token_secret: SecretStr = SecretStr("local-dev-only-change-me")
    spacy_model: str = "en_core_web_sm"

    # --- Observability ------------------------------------------------------------------------
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = "contractreview"
    # Agent address: when both are set, traces go to the agent's environment project
    # (e.g. contractreview-local / -staging / -production) instead of LANGSMITH_PROJECT.
    langsmith_agent_id: str | None = None
    langsmith_agent_environment: str | None = None  # local | development | staging | production
    langsmith_endpoint: str | None = None  # e.g. the EU region endpoint
    release: str = "dev"  # set to the git SHA in CI / deployments; tagged on every trace

    # --- Sign-in and permissions (see app/core/auth.py) ---------------------------------------
    auth_mode: Literal["off", "cognito"] = "off"
    cognito_user_pool_id: str | None = None  # e.g. us-east-1_AbCdEf123
    cognito_client_id: str | None = None
    editors_group: str = "contract-editors"  # may upload, amend and delete contracts

    # --- AWS ----------------------------------------------------------------------------------
    aws_region: str = "us-east-1"
    file_store: Literal["db", "s3"] = "db"  # where original uploads are kept
    s3_documents_bucket: str | None = None
    bedrock_embedding_model: str = "amazon.titan-embed-text-v2:0"
    # On an Anthropic API outage (5xx, overload, connection error) retry the same call on Claude
    # through Bedrock, with the `anthropic.`-prefixed model ID. Off by default.
    bedrock_fallback: bool = False

    # --- Prompt caching -----------------------------------------------------------------------
    # 5m suits local work and evals (calls seconds apart); 1h suits a deployed app where a
    # lawyer's next question may come 20 minutes later (1h writes cost 2x input instead of 1.25x).
    prompt_cache_ttl: Literal["5m", "1h"] = "5m"

    # --- Answer quality -----------------------------------------------------------------------
    verify_answers: bool = True  # Chain-of-Verification after the draft

    # --- Conversations ------------------------------------------------------------------------
    history_tokens_for_rewrite: int = 1500  # trim_messages budget for the follow-up rewrite
    clear_tool_uses_trigger_tokens: int = 30000  # server-side clearing of old memory-tool results
    clear_tool_uses_keep: int = 3
    compaction_trigger_tokens: int = 150000  # server-side compaction of long conversations

    @model_validator(mode="after")
    def _database_url_from_parts(self) -> "Settings":
        if self.db_host and self.db_user and self.db_password:
            from urllib.parse import quote

            pw = quote(self.db_password.get_secret_value(), safe="")
            self.database_url = (
                f"postgresql://{quote(self.db_user, safe='')}:{pw}@{self.db_host}:{self.db_port}/"
                f"{self.db_name}?sslmode=require"
            )
        return self

    def model_for(self, task: str) -> str:
        """The Claude model for one call: per-task override > helper tier > strong tier >
        the default (answer) model."""
        if task in self.anthropic_task_models:
            return self.anthropic_task_models[task]
        if task in HELPER_TASKS:
            return self.anthropic_helper_model
        if task in STRONG_TASKS:
            return self.anthropic_strong_model
        return self.anthropic_model

    def model_summary(self) -> str:
        """One line for reports and traces, e.g. 'answers claude-sonnet-5-5, helpers ...'."""
        parts = [
            f"answers {self.anthropic_model}",
            f"helpers {self.anthropic_helper_model}",
            f"verifier/judges {self.anthropic_strong_model}",
        ]
        parts += [f"{t} {m}" for t, m in sorted(self.anthropic_task_models.items())]
        return ", ".join(parts)


@lru_cache
def get_settings() -> Settings:
    return Settings()
