"""/chat (Server-Sent Events), /sessions and matter memory."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.ask import RetrievalControls
from app.api.deps import Services, get_services
from app.services.conversations import SessionNotFound

router = APIRouter(tags=["chat"])
log = logging.getLogger(__name__)

_MATTER = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"


class CreateSession(BaseModel):
    matter_id: str = Field(pattern=_MATTER, description="e.g. northwind-renewal")


class ChatRequest(RetrievalControls):
    question: str = Field(min_length=1, max_length=4000)
    session_id: str | None = None
    matter_id: str | None = Field(default=None, pattern=_MATTER)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/sessions", status_code=201)
def create_session(req: CreateSession, svc: Services = Depends(get_services)) -> dict:
    sid = svc.conversations.create_session(req.matter_id)
    return {"session_id": sid, "matter_id": req.matter_id}


@router.get("/sessions/{session_id}")
def get_session(session_id: str, svc: Services = Depends(get_services)) -> dict:
    try:
        session = svc.conversations.get_session(session_id)
    except SessionNotFound as e:
        raise HTTPException(404, f"Unknown session {session_id}") from e
    return {
        **session,
        "turns": svc.conversations.turns(session_id),
        "memory_files": svc.conversations.memory_list(session["matter_id"]),
    }


@router.get("/matters/{matter_id}/memory")
def get_memory(matter_id: str, svc: Services = Depends(get_services)) -> dict:
    """Memory files are stored with PII tokens (that's what the model wrote); the authorised
    user sees them with real names restored."""
    files = svc.conversations.memory_list(matter_id)

    def show(text: str | None) -> str | None:
        return svc.redactor.restore(text) if (svc.redactor and text) else text

    return {
        "matter_id": matter_id,
        "files": [
            {**f, "content": show(svc.conversations.memory_get(matter_id, f["path"]))}
            for f in files
        ],
    }


@router.post("/chat")
def chat(req: ChatRequest, svc: Services = Depends(get_services)) -> StreamingResponse:
    """Stream one chat turn. Pass `session_id` to continue, or `matter_id` to start a session."""
    if req.session_id:
        try:
            svc.conversations.get_session(req.session_id)
        except SessionNotFound as e:
            raise HTTPException(404, f"Unknown session {req.session_id}") from e
    elif not req.matter_id:
        raise HTTPException(422, "Provide session_id (continue) or matter_id (new session)")

    def events() -> Iterator[str]:
        try:
            for event, data in svc.chat.stream_turn(
                question=req.question,
                session_id=req.session_id,
                matter_id=req.matter_id,
                opts=req.options(svc),
                verify=req.verify_enabled(svc),
            ):
                yield _sse(event, data)
        except Exception as e:  # the HTTP status is already 200; report in-band
            log.exception("chat turn failed")
            yield _sse("error", {"message": str(e)})

    return StreamingResponse(events(), media_type="text/event-stream")
