"""/chat (Server-Sent Events), /sessions, matters, their members and memory.

Every route here is scoped to a matter: the caller must be a member (see app/api/access.py).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.access import require_matter, require_owner
from app.api.ask import RetrievalControls
from app.api.deps import Services, get_services
from app.core.auth import Principal, current_user
from app.services.conversations import SessionNotFound

router = APIRouter(tags=["chat"])
log = logging.getLogger(__name__)

_MATTER = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"
_EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class CreateSession(BaseModel):
    matter_id: str = Field(pattern=_MATTER, description="e.g. northwind-renewal")


class ChatRequest(RetrievalControls):
    question: str = Field(min_length=1, max_length=4000)
    session_id: str | None = None
    matter_id: str | None = Field(default=None, pattern=_MATTER)


class AddMember(BaseModel):
    email: str = Field(pattern=_EMAIL, max_length=254)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _session_matter(svc: Services, session_id: str) -> str:
    try:
        return svc.conversations.get_session(session_id)["matter_id"]
    except SessionNotFound as e:
        raise HTTPException(404, f"Unknown session {session_id}") from e


# ---------------------------------------------------------------------- sessions and chat
@router.post("/sessions", status_code=201)
def create_session(
    req: CreateSession,
    svc: Services = Depends(get_services),
    user: Principal = Depends(current_user),
) -> dict:
    require_matter(svc, user, req.matter_id, claim=True)
    sid = svc.conversations.create_session(req.matter_id)
    return {"session_id": sid, "matter_id": req.matter_id}


@router.get("/sessions/{session_id}")
def get_session(
    session_id: str,
    svc: Services = Depends(get_services),
    user: Principal = Depends(current_user),
) -> dict:
    matter = _session_matter(svc, session_id)
    require_matter(svc, user, matter)
    return {
        **svc.conversations.get_session(session_id),
        "turns": svc.conversations.turns(session_id),
        "memory_files": svc.conversations.memory_list(matter),
    }


@router.post("/chat")
def chat(
    req: ChatRequest,
    svc: Services = Depends(get_services),
    user: Principal = Depends(current_user),
) -> StreamingResponse:
    """Stream one chat turn. Pass `session_id` to continue, or `matter_id` to start a session."""
    if req.session_id:
        require_matter(svc, user, _session_matter(svc, req.session_id))
    elif req.matter_id:
        require_matter(svc, user, req.matter_id, claim=True)
    else:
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


# ---------------------------------------------------------------------- matters
@router.get("/matters")
def my_matters(
    svc: Services = Depends(get_services), user: Principal = Depends(current_user)
) -> dict:
    """The matters the caller belongs to (with auth off: none are tracked)."""
    return {
        "email": user.email,
        "matters": [] if user.local else svc.conversations.matters_for(user.email),
    }


@router.get("/matters/{matter_id}/members")
def list_members(
    matter_id: str,
    svc: Services = Depends(get_services),
    user: Principal = Depends(current_user),
) -> dict:
    require_matter(svc, user, matter_id)
    return {"matter_id": matter_id, "members": svc.conversations.members(matter_id)}


@router.post("/matters/{matter_id}/members", status_code=201)
def add_member(
    matter_id: str,
    req: AddMember,
    svc: Services = Depends(get_services),
    user: Principal = Depends(current_user),
) -> dict:
    require_owner(svc, user, matter_id)
    svc.conversations.add_member(matter_id, req.email.lower(), added_by=user.email)
    return {"matter_id": matter_id, "members": svc.conversations.members(matter_id)}


@router.delete("/matters/{matter_id}/members/{email}")
def remove_member(
    matter_id: str,
    email: str,
    svc: Services = Depends(get_services),
    user: Principal = Depends(current_user),
) -> dict:
    require_owner(svc, user, matter_id)
    n = svc.conversations.remove_member(matter_id, email.lower())
    if n == 0:
        raise HTTPException(404, f"{email} is not a removable member of {matter_id}")
    return {"matter_id": matter_id, "members": svc.conversations.members(matter_id)}


@router.get("/matters/{matter_id}/memory")
def get_memory(
    matter_id: str,
    svc: Services = Depends(get_services),
    user: Principal = Depends(current_user),
) -> dict:
    """Memory files are stored with PII tokens (that's what the model wrote); a member of the
    matter sees them with real names restored."""
    require_matter(svc, user, matter_id)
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
