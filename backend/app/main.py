"""FastAPI entry point: `uvicorn app.main:app`."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from langchain_core.embeddings import Embeddings

from app.api import ask, documents
from app.api.deps import Services
from app.core.config import Settings, get_settings
from app.core.embeddings import build_embeddings
from app.core.llm import AnswerLLM, build_llm
from app.services.ingestion import IngestionService
from app.services.store import ClauseStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def create_app(
    settings: Settings | None = None,
    *,
    llm: AnswerLLM | None = None,
    embeddings: Embeddings | None = None,
) -> FastAPI:
    """App factory. Tests pass a FakeLLM / HashingEmbeddings; production builds the real ones."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = ClauseStore(settings.database_url, settings.embedding_dim)
        store.init_schema()
        emb = embeddings or build_embeddings(settings)
        app.state.services = Services(
            settings=settings,
            store=store,
            embeddings=emb,
            llm=llm or build_llm(settings),
            ingestion=IngestionService(store, emb, settings),
        )
        yield

    app = FastAPI(title="ContractReview API", version="0.1.0", lifespan=lifespan)
    app.include_router(documents.router)
    app.include_router(ask.router)

    @app.get("/health", tags=["ops"])
    def health() -> dict:
        svc: Services = app.state.services
        return {
            "status": "ok",
            "database": svc.store.ping(),
            "llm_provider": settings.llm_provider,
            "embeddings_provider": settings.embeddings_provider,
        }

    return app


app = create_app()
