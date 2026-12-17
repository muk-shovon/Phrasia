"""Operational endpoints: metrics snapshot and audit trail (admin only)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from backend import observability
from backend.api.deps import get_current_user, require_owner
from backend.api.errors import fail
from backend.auth import UserContext
from backend.db import repository

router = APIRouter(
    prefix="/api/ops", tags=["ops"], dependencies=[Depends(require_owner)]
)


def _require_admin(user: UserContext) -> None:
    if not user.is_admin:
        raise fail(403, "Operational endpoints require an administrator account.", "forbidden")


@router.get("/metrics")
def metrics(window_hours: float = Query(default=24.0, ge=0.1, le=24 * 30),
            user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    _require_admin(user)
    return observability.metrics_snapshot(window_hours)


@router.get("/audit")
def audit(limit: int = Query(default=100, ge=1, le=1000),
          user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    _require_admin(user)
    return {"events": repository.list_audit(limit=limit)}
