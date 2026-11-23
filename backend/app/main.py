"""FastAPI entry point: `uvicorn app.main:app`."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from langchain_core.embeddings import Embeddings

from app.agents.chat import ChatService
from app.agents.prompts import build_system, load_playbook
from app.agents.query import make_query_generator
from app.api import ask, chat, documents
from app.api.deps import Services
from app.core.config import Settings, get_settings
from app.core.embeddings import build_embeddings
from app.core.llm import AnswerLLM, build_llm
from app.services.conversations import ConversationStore
from app.services.ingestion import IngestionService
from app.services.retrieval import Reranker, RetrievalPipeline, build_reranker
from app.services.store import ClauseStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def create_app(
    settings: Settings | None = None,
    *,
    llm: AnswerLLM | None = None,
    embeddings: Embeddings | None = None,
    reranker: Reranker | None = None,
) -> FastAPI:
    """App factory. Tests pass fakes; production builds the real providers from settings."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = ClauseStore(settings.database_url, settings.embedding_dim)
        store.init_schema()
        conversations = ConversationStore(settings.database_url)
        conversations.init_schema()
        emb = embeddings or build_embeddings(settings)
        model = llm or build_llm(settings)
        pipeline = RetrievalPipeline(
            store,
            emb,
            settings,
            reranker=reranker or build_reranker(settings),
            query_generator=make_query_generator(model),
        )
        system = build_system(load_playbook(settings.playbook_path))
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
        )
        yield

    app = FastAPI(title="ContractReview API", version="0.2.0", lifespan=lifespan)
    app.include_router(documents.router)
    app.include_router(ask.router)
    app.include_router(chat.router)

    @app.get("/health", tags=["ops"])
    def health() -> dict:
        svc: Services = app.state.services
        return {
            "status": "ok",
            "database": svc.store.ping(),
            "llm_provider": settings.llm_provider,
            "embeddings_provider": settings.embeddings_provider,
            "retrieval_mode": settings.retrieval_mode,
            "reranker": svc.pipeline.reranker.name,
            "playbook_loaded": len(svc.system) > 1,
        }

    return app


app = create_app()
