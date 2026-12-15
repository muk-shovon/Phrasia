"""Shared API dependencies."""
from __future__ import annotations

import hmac
import os
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

_bearer = HTTPBearer(auto_error=False)
_EXPECTED = os.environ.get("PHRASIA_AUTH_TOKEN", "")


async def require_owner(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> None:
    """Owner gate used by every router.

    When ``PHRASIA_AUTH_TOKEN`` is set, every request must carry a matching
    bearer token. Without it the app runs in local single-user mode; ``run.py``
    refuses to bind to a non-loopback address unless a token is configured.
    """
    if not _EXPECTED:
        return
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    if not hmac.compare_digest(credentials.credentials, _EXPECTED):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
