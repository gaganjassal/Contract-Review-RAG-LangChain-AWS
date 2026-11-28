"""Who is calling, and what they may do.

    AUTH_MODE=off      local development and tests: every caller is a built-in "local" user who
                       is a contract editor and a member of every matter
    AUTH_MODE=cognito  every request (except /health) must carry `Authorization: Bearer <token>`,
                       a Cognito **ID token** from the app's user pool

Two permission rules, enforced by the API (never by hiding buttons alone):

| Action                                           | Who may do it                        |
|--------------------------------------------------|--------------------------------------|
| upload, amend or delete contracts; start an eval | members of the `contract-editors` group |
| read contracts, /ask, /compare                   | any signed-in user                   |
| a matter's chats, sessions and memory            | members of that matter only          |

Matter membership lives in Postgres (`matter_members`, see conversations.py). The first person to
open a new matter becomes its owner; the owner adds colleagues by email.

Why the ID token and not the access token: the ID token carries `email` and `cognito:groups`,
which both rules need, so the API does not have to call Cognito on every request. It is verified
exactly like an access token - signature against the pool's published keys (JWKS), issuer,
audience (= this app's client ID), expiry, and `token_use == "id"`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Protocol

from fastapi import Depends, HTTPException, Request

from app.core.config import Settings

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Principal:
    sub: str  # Cognito's stable user ID
    email: str  # lower-cased; matter membership is keyed by it
    groups: frozenset[str] = field(default_factory=frozenset)
    editors_group: str = "contract-editors"
    local: bool = False  # AUTH_MODE=off: allowed everywhere

    @property
    def is_editor(self) -> bool:
        return self.local or self.editors_group in self.groups


class TokenVerifier(Protocol):
    def verify(self, token: str) -> Principal: ...


class AuthError(Exception):
    pass


class CognitoVerifier:
    """Verifies Cognito ID tokens. The signing keys are fetched once and cached by PyJWT."""

    def __init__(self, settings: Settings) -> None:
        import jwt

        if not (settings.cognito_user_pool_id and settings.cognito_client_id):
            raise ValueError("AUTH_MODE=cognito needs COGNITO_USER_POOL_ID and COGNITO_CLIENT_ID")
        region = settings.cognito_user_pool_id.split("_", 1)[0]
        self.issuer = f"https://cognito-idp.{region}.amazonaws.com/{settings.cognito_user_pool_id}"
        self.client_id = settings.cognito_client_id
        self.editors_group = settings.editors_group
        self._jwks = jwt.PyJWKClient(f"{self.issuer}/.well-known/jwks.json", cache_keys=True)

    def verify(self, token: str) -> Principal:
        import jwt

        try:
            key = self._jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self.client_id,
                issuer=self.issuer,
                options={"require": ["exp", "iat", "sub", "token_use"]},
            )
        except jwt.PyJWTError as e:
            raise AuthError(f"invalid token: {e}") from e
        if claims.get("token_use") != "id":
            raise AuthError("expected an ID token")
        email = (claims.get("email") or "").lower()
        if not email:
            raise AuthError("token has no email")
        return Principal(
            sub=claims["sub"],
            email=email,
            groups=frozenset(claims.get("cognito:groups", [])),
            editors_group=self.editors_group,
        )


LOCAL_USER = Principal(sub="local", email="local@localhost", local=True)


def build_verifier(settings: Settings) -> TokenVerifier | None:
    """None when auth is off."""
    if settings.auth_mode == "off":
        return None
    return CognitoVerifier(settings)


# ---------------------------------------------------------------------- FastAPI dependencies
def current_user(request: Request) -> Principal:
    verifier: TokenVerifier | None = getattr(request.app.state, "auth", None)
    if verifier is None:
        return LOCAL_USER
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Sign in required", headers={"WWW-Authenticate": "Bearer"})
    try:
        return verifier.verify(token)
    except AuthError as e:
        log.info("rejected token: %s", e)
        raise HTTPException(
            401, "Invalid or expired sign-in", headers={"WWW-Authenticate": "Bearer"}
        ) from e


def require_editor(user: Principal = Depends(current_user)) -> Principal:
    if not user.is_editor:
        raise HTTPException(403, "Only contract editors can change the contract library")
    return user
