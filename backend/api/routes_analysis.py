"""Plagiarism/similarity check, reference library and the local style signal."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends

from backend.api.deps import get_current_user, require_owner
from backend.api.errors import fail
from backend.api.schemas import ReferenceRequest, TextRequest
from backend.auth import UserContext
from backend.db import repository
from backend.core import detector, plagiarism

router = APIRouter(prefix="/api", tags=["analysis"], dependencies=[Depends(require_owner)])


def _record(kind: str, text: str, result: dict[str, Any], user: UserContext) -> None:
    repository.add_analysis(
        kind, " ".join(text.split())[:280], json.dumps(result), owner_id=user.id
    )


@router.post("/plagiarism/check")
async def check_plagiarism(payload: TextRequest,
                           user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    references = repository.reference_documents_with_content(owner_id=user.id)
    result = plagiarism.check(payload.text, references)
    _record("plagiarism", payload.text, result, user)
    return result


@router.get("/plagiarism/references")
async def list_references(user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    return {"references": repository.list_reference_documents(owner_id=user.id)}


@router.post("/plagiarism/references", status_code=201)
async def add_reference(payload: ReferenceRequest,
                        user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    text = payload.text.strip()
    if not text:
        raise fail(422, "The reference text is empty.", "invalid_input")
    title = (payload.title or "").strip() or "Untitled reference"
    reference_id = repository.add_reference_document(
        title[:200], text, len(text.split()), owner_id=user.id
    )
    return {
        "id": reference_id,
        "title": title[:200],
        "word_count": len(text.split()),
    }


@router.delete("/plagiarism/references/{reference_id}")
async def delete_reference(reference_id: int,
                           user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    if not repository.delete_reference_document(reference_id, owner_id=user.id):
        raise fail(404, "That reference does not exist.", "not_found")
    return {"deleted": True, "reference_id": reference_id}


@router.post("/detector/check")
async def detect_style(payload: TextRequest,
                       user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    result = detector.analyze(payload.text)
    _record("detector", payload.text, result, user)
    return result


@router.post("/score")
async def proxy_score(payload: TextRequest,
                      user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    from backend.engine import proxy

    result = proxy.score(payload.text)
    _record("proxy_score", payload.text, result, user)
    return result
