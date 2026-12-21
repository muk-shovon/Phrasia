"""Document history: list, reopen, delete (owner-scoped)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from backend.api.deps import get_current_user, require_owner
from backend.api.errors import fail
from backend.auth import UserContext
from backend.db import repository
from backend.engine import dash_clean

router = APIRouter(prefix="/api", tags=["library"], dependencies=[Depends(require_owner)])


@router.get("/documents")
async def list_documents(limit: int = 100,
                         user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    limit = max(1, min(limit, 200))
    documents = repository.list_documents(limit, owner_id=user.id)
    for document in documents:
        latest_type = document.pop("latest_version_type", None)
        excerpt = document.get("latest_excerpt")
        if latest_type == "humanized" and isinstance(excerpt, str):
            document["latest_excerpt"] = dash_clean.sanitize_dashes(excerpt)
    return {"documents": documents}


@router.get("/documents/{document_id}")
async def get_document(document_id: int,
                       user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    document = repository.get_document(document_id, owner_id=user.id)
    if document is None:
        raise fail(404, "That document does not exist.", "not_found")
    versions = repository.versions_with_content(document_id)
    for version in versions:
        if version.get("version_type") == "humanized" and isinstance(version.get("content"), str):
            # Old saved humanized versions may predate the no-dash rule; the
            # stored original stays intact, but replaying it never shows —/–.
            version["content"] = dash_clean.sanitize_dashes(version["content"])
    document["versions"] = versions
    humanized = repository.latest_version(document_id, "humanized")
    source = repository.latest_version(document_id, "source")
    if humanized:
        document["content"] = dash_clean.sanitize_dashes(humanized)
    else:
        document["content"] = source or ""
    return document


@router.delete("/documents/{document_id}")
async def delete_document(document_id: int,
                          user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    if not repository.delete_document(document_id, owner_id=user.id):
        raise fail(404, "That document does not exist.", "not_found")
    return {"deleted": True, "document_id": document_id}
