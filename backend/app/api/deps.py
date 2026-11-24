"""Shared services, built once at startup and stored on `app.state`."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from langchain_core.embeddings import Embeddings

from app.agents.chat import ChatService
from app.core.config import Settings
from app.core.llm import AnswerLLM, System
from app.eval.store import EvalStore
from app.services.conversations import ConversationStore
from app.services.ingestion import IngestionService
from app.services.pii import PIIRedactor
from app.services.retrieval import RetrievalPipeline
from app.services.store import ClauseStore


@dataclass
class Services:
    settings: Settings
    store: ClauseStore
    embeddings: Embeddings
    llm: AnswerLLM
    ingestion: IngestionService
    pipeline: RetrievalPipeline
    conversations: ConversationStore
    chat: ChatService
    system: System
    evals: EvalStore
    redactor: PIIRedactor | None = None


def get_services(request: Request) -> Services:
    return request.app.state.services
