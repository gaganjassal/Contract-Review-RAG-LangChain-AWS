"""Shared services, built once at startup and stored on `app.state`."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from langchain_core.embeddings import Embeddings

from app.core.config import Settings
from app.core.llm import AnswerLLM
from app.services.ingestion import IngestionService
from app.services.store import ClauseStore


@dataclass
class Services:
    settings: Settings
    store: ClauseStore
    embeddings: Embeddings
    llm: AnswerLLM
    ingestion: IngestionService


def get_services(request: Request) -> Services:
    return request.app.state.services
