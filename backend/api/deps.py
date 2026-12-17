"""Shared API dependencies: current-user resolution for every router."""
from __future__ import annotations

import hashlib
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend import auth as auth_module
from backend.auth import UserContext

_bearer = HTTPBearer(auto_error=False)


def _unauthorized(exc: auth_module.AuthError) -> HTTPException:
    return HTTPException(
        status_code=exc.status,
        detail={"error": {"code": exc.code, "message": exc.message}},
    )


def client_ip(request: Request) -> str:
    return _client_ip(request)


def ip_hash(request: Request) -> str:
    return hashlib.sha256(_client_ip(request).encode()).hexdigest()[:16]


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def _record_failure(request: Request, exc: auth_module.AuthError) -> None:
    if auth_module.auth_mode() == "local":  # local mode never really fails
        return
    try:
        from backend.db import repository

        ip_hash = hashlib.sha256(_client_ip(request).encode()).hexdigest()[:16]
        repository.record_audit(
            actor_user_id="", ip_hash=ip_hash, action="auth.failed",
            target=request.url.path, metadata={"code": exc.code},
        )
    except Exception:
        pass  # auditing must never mask the authentication result


def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> UserContext:
    try:
        if credentials is not None and credentials.scheme.lower() == "bearer":
            user = auth_module.resolve_bearer(credentials.credentials)
        elif request.cookies.get("access_token"):
            user = auth_module.resolve_cookie_token(request.cookies["access_token"])
        else:
            user = auth_module.resolve_bearer(None)
    except auth_module.AuthError as exc:
        _record_failure(request, exc)
        raise _unauthorized(exc) from exc
    request.state.user = user
    request.state.user_id = user.id
    return user


async def require_owner(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> None:
    """Router-level gate: authenticate (mode-dependent) and stash the user."""
    get_current_user(request, credentials)
