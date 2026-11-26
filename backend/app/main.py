"""FastAPI entry point: `uvicorn app.main:app`."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from langchain_core.embeddings import Embeddings

from app.agents.chat import ChatService
from app.agents.prompts import build_system, load_playbook
from app.agents.query import make_query_generator
from app.api import ask, chat, documents
from app.api import eval as eval_api
from app.api.deps import Services
from app.core import tracing
from app.core.auth import Principal, TokenVerifier, build_verifier, current_user
from app.core.config import Settings, get_settings
from app.core.embeddings import build_embeddings
from app.core.llm import AnswerLLM, RedactingLLM, build_llm
from app.eval.store import EvalStore
from app.services.conversations import ConversationStore
from app.services.files import FileStore, build_file_store
from app.services.ingestion import IngestionService
from app.services.pii import PIIRedactor, PostgresVault
from app.services.retrieval import Reranker, RetrievalPipeline, build_reranker
from app.services.store import ClauseStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def create_app(
    settings: Settings | None = None,
    *,
    llm: AnswerLLM | None = None,
    embeddings: Embeddings | None = None,
    reranker: Reranker | None = None,
    auth: TokenVerifier | None = None,
    files: FileStore | None = None,
) -> FastAPI:
    """App factory. Tests pass fakes; production builds the real providers from settings."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # None = AUTH_MODE=off (local development): every caller is the local editor.
        app.state.auth = auth or build_verifier(settings)
        store = ClauseStore(
            settings.database_url,
            settings.embedding_dim,
            files=files or build_file_store(settings),
        )
        store.init_schema()
        conversations = ConversationStore(settings.database_url)
        conversations.init_schema()
        evals = EvalStore(settings.database_url)
        evals.init_schema()
        emb = embeddings or build_embeddings(settings)
        model = llm or build_llm(settings)
        redactor = None
        if settings.pii_redaction:
            vault = PostgresVault(settings.database_url)
            vault.init_schema()
            redactor = PIIRedactor(
                vault,
                settings.pii_token_secret.get_secret_value(),
                known_people=_cached_people(store),
                model=settings.spacy_model,
            )
            model = RedactingLLM(model, redactor)
        # Fails startup (loudly) if tracing is on but the key is missing or rejected.
        app.state.tracing = tracing.configure(
            settings, redact=redactor.redact if redactor else None
        )
        pipeline = RetrievalPipeline(
            store,
            emb,
            settings,
            reranker=reranker or build_reranker(settings),
            query_generator=make_query_generator(model),
        )
        system = build_system(load_playbook(settings.playbook_path), settings.prompt_cache_ttl)
        app.state.services = Services(
            settings=settings,
            store=store,
            embeddings=emb,
            llm=model,
            ingestion=IngestionService(store, emb, settings),
            pipeline=pipeline,
            conversations=conversations,
            chat=ChatService(pipeline, model, conversations, settings, system),
            system=system,
            evals=evals,
            redactor=redactor,
        )
        yield
        tracing.flush()

    app = FastAPI(title="ContractReview API", version="0.4.0", lifespan=lifespan)
    app.include_router(documents.router)
    app.include_router(ask.router)
    app.include_router(chat.router)
    app.include_router(eval_api.router)

    @app.get("/me", tags=["auth"])
    def me(user: Principal = Depends(current_user)) -> dict:
        """Who the caller is and what the UI should offer them."""
        return {
            "email": user.email,
            "is_editor": user.is_editor,
            "groups": sorted(user.groups),
            "auth_mode": settings.auth_mode,
        }

    # Public on purpose: the load balancer's health check has no token.
    @app.get("/health", tags=["ops"])
    def health() -> dict:
        svc: Services = app.state.services
        return {
            "status": "ok",
            "database": svc.store.ping(),
            "llm_provider": settings.llm_provider,
            "models": {
                "answers": settings.anthropic_model,
                "helpers": settings.anthropic_helper_model,
                "verifier_judges": settings.anthropic_strong_model,
                "overrides": settings.anthropic_task_models,
            },
            "embeddings_provider": settings.embeddings_provider,
            "auth_mode": settings.auth_mode,
            "file_store": settings.file_store,
            "bedrock_fallback": settings.bedrock_fallback,
            "prompt_cache_ttl": settings.prompt_cache_ttl,
            "retrieval_mode": settings.retrieval_mode,
            "reranker": svc.pipeline.reranker.name,
            "playbook_loaded": len(svc.system) > 1,
            "pii_redaction": svc.redactor is not None,
            "tracing": {
                "enabled": app.state.tracing.enabled,
                "project": app.state.tracing.project,
                "release": settings.release,
            },
        }

    return app


def _cached_people(store: ClauseStore):
    """People named in the library, re-read only when the corpus version changes."""
    cache: dict = {"version": None, "names": []}

    def people() -> list[str]:
        version = store.corpus_version()
        if version != cache["version"]:
            cache["names"], cache["version"] = store.people_in_library(), version
        return cache["names"]

    return people


app = create_app()
