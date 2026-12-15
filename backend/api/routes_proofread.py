"""POST /api/proofread: local comparison of a rewrite against its original."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.api.deps import require_owner
from backend.api.schemas import ProofreadRequest
from backend.core import proofread as proofread_engine

router = APIRouter(
    prefix="/api", tags=["proofread"], dependencies=[Depends(require_owner)]
)


@router.post("/proofread")
def create_proofread(payload: ProofreadRequest) -> dict:
    """Report meaning/grammar/layout issues; never silently change text."""
    return proofread_engine.proofread(
        payload.original,
        payload.rewritten,
        purpose=payload.purpose,
        tone=payload.tone,
    )
