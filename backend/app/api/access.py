"""Matter-level access checks, shared by the chat and matter endpoints."""

from __future__ import annotations

from fastapi import HTTPException

from app.api.deps import Services
from app.core.auth import Principal


def require_matter(svc: Services, user: Principal, matter_id: str, *, claim: bool = False) -> None:
    """403 unless `user` belongs to the matter. With claim=True a matter nobody belongs to yet
    is created with `user` as its owner (starting a chat on a new matter)."""
    if user.local:
        return
    convo = svc.conversations
    ok = (
        convo.claim_or_check(matter_id, user.email)
        if claim
        else bool(convo.member_role(matter_id, user.email))
    )
    if not ok:
        raise HTTPException(403, f"You are not a member of matter {matter_id}")


def require_owner(svc: Services, user: Principal, matter_id: str) -> None:
    if user.local:
        return
    if svc.conversations.member_role(matter_id, user.email) != "owner":
        raise HTTPException(403, f"Only the owner of matter {matter_id} can change its members")
