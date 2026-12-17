"""Document history: list, reopen, delete (owner-scoped)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from backend.api.deps import get_current_user, require_owner
from backend.api.errors import fail
from backend.auth import UserContext
from backend.db import repository

router = APIRouter(prefix="/api", tags=["library"], dependencies=[Depends(require_owner)])


@router.get("/documents")
async def list_documents(limit: int = 100,
                         user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    limit = max(1, min(limit, 200))
    return {"documents": repository.list_documents(limit, owner_id=user.id)}


@router.get("/documents/{document_id}")
async def get_document(document_id: int,
                       user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    document = repository.get_document(document_id, owner_id=user.id)
    if document is None:
        raise fail(404, "That document does not exist.", "not_found")
    versions = repository.versions_with_content(document_id)
    document["versions"] = versions
    document["content"] = repository.latest_version(document_id, "humanized") or repository.latest_version(document_id, "source") or ""
    return document


@router.delete("/documents/{document_id}")
async def delete_document(document_id: int,
                          user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    if not repository.delete_document(document_id, owner_id=user.id):
        raise fail(404, "That document does not exist.", "not_found")
    return {"deleted": True, "document_id": document_id}
