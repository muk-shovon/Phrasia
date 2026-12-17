"""Account privacy endpoints: policy summary, training consent, deletion."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from backend import auth as auth_module
from backend.api.deps import get_current_user, ip_hash, require_owner
from backend.api.errors import fail
from backend.api.schemas import ConsentRequest, DeleteAccountRequest
from backend.auth import UserContext
from backend.config import retention_days
from backend.db import repository

router = APIRouter(
    prefix="/api/account", tags=["account"], dependencies=[Depends(require_owner)]
)

_DATA_CATEGORIES = [
    "documents and versions you create",
    "rewrite jobs and their progress events",
    "reference documents",
    "analyses, feedback and calibration rows you submit",
    "usage and rate-limit counters",
    "audit and request logs (metadata only, no text content)",
]


@router.get("/privacy")
def privacy(user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    from backend.core import groq as groq_client

    return {
        "retention_days": retention_days(),
        "training_consent": user.training_consent,
        "training_default": "opt-in only; user text is never used for training by default",
        "data_categories": _DATA_CATEGORIES,
        "provider_processing": (
            "If a Groq API key is configured on this deployment, submitted text "
            "is sent to Groq for rewriting; otherwise it stays local."
            if groq_client.configured() else
            "No external AI provider is configured; text stays on this machine."
        ),
        "deletion": "DELETE /api/account removes your documents, jobs, references, analyses, feedback, usage and sessions.",
    }


@router.post("/training-consent")
def training_consent(payload: ConsentRequest, request: Request,
                     user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    repository.set_training_consent(user.id, payload.granted)
    repository.record_audit(
        actor_user_id=user.id, ip_hash=ip_hash(request),
        action="account.training_consent", target="granted" if payload.granted else "revoked",
    )
    return {"training_consent": payload.granted}


@router.delete("")
def delete_account(payload: DeleteAccountRequest, request: Request,
                   user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    if not payload.confirm:
        raise fail(422, "Send {\"confirm\": true} to delete this account and its data.", "invalid_input")
    row = repository.get_user(user.id) or {}
    if row.get("password_hash") and not auth_module.verify_password(
        payload.password or "", row.get("password_hash")
    ):
        raise fail(401, "Enter your current password to delete this account.", "invalid_credentials")
    counts = repository.delete_user_data(user.id)
    repository.revoke_all_sessions(user.id)
    deleted_user = False
    if user.provider not in {"local", "token"}:
        repository.delete_user_row(user.id)
        deleted_user = True
    else:
        # Local/operator accounts are system-owned: their data is deleted but
        # the local profile (and, for local mode, the settings file key) is
        # scrubbed so the machine returns to a clean state.
        from backend.api.routes_settings import save_settings

        save_settings({"groq_api_key": ""})
    repository.record_audit(
        actor_user_id=user.id, ip_hash=ip_hash(request),
        action="account.deleted", target=user.id, metadata={"counts": counts},
    )
    return {"deleted": True, "user_deleted": deleted_user, "counts": counts}
