"""Health and product metadata endpoints.""" 
from __future__ import annotations

from fastapi import APIRouter, Depends

from backend import levels
from backend.api.deps import require_owner

router = APIRouter(prefix="/api", tags=["meta"], dependencies=[Depends(require_owner)])

APP_VERSION = "1.0.0"


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": APP_VERSION}


@router.get("/levels")
async def product_levels() -> dict[str, object]:
    """The shipped edit levels, with their explicit targets."""
    table = levels.validate()
    shipped = [
        spec.as_dict()
        for spec in levels.all_levels().values()
        if spec.shipped
    ]
    return {
        "version": table["version"],
        "default": table["default"],
        "levels": shipped,
        "unshipped": table["unshipped"],
    }
