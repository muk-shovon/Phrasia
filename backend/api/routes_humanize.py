"""Rewriting, progress jobs, sentence refreshes and text/DOCX export."""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend import plans
from backend.api import jobs
from backend.api.deps import get_current_user, ip_hash, require_owner
from backend.api.errors import fail
from backend.auth import UserContext
from backend.core import policy as content_policy
from backend.core import groq as groq_client
from backend.api.schemas import (
    AlternativesRequest,
    ExportRequest,
    FeedbackRequest,
    HumanizeRequest,
    SentenceRequest,
)
from backend.core import alternatives, humanizer
from backend.api.routes_settings import load_settings, user_groq_key
from backend.core.documents import export_docx, safe_filename
from backend.core.rewrite_diff import diff_from_alignment
from backend.db import repository
from backend.engine import dash_clean

router = APIRouter(prefix="/api", tags=["humanize"], dependencies=[Depends(require_owner)])
_WORD = re.compile(r"\S+")

Progress = Callable[[str, int, int, str], None]


def _clean_humanize_result(result: Any) -> Any:
    """Sanitize humanized text fields at the display boundary.

    New rewrites are already dash-free; this also protects replay of older
    stored results. Source fields are left byte-exact.
    """
    if not isinstance(result, dict):
        return result
    cleaned = dict(result)
    for key in ("rewritten", "text"):
        if isinstance(cleaned.get(key), str):
            cleaned[key] = dash_clean.sanitize_dashes(cleaned[key])
    if isinstance(cleaned.get("partial"), str):
        cleaned["partial"] = dash_clean.sanitize_dashes(cleaned["partial"])
    sentences = cleaned.get("sentences")
    if isinstance(sentences, list):
        rows = []
        for item in sentences:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                row = dict(item)
                row["text"] = dash_clean.sanitize_dashes(row["text"])
                rows.append(row)
            else:
                rows.append(item)
        cleaned["sentences"] = rows
    alignment = cleaned.get("alignment")
    if isinstance(alignment, list):
        rows = []
        for item in alignment:
            if isinstance(item, dict) and isinstance(item.get("output_text"), str):
                row = dict(item)
                row["output_text"] = dash_clean.sanitize_dashes(row["output_text"])
                rows.append(row)
            else:
                rows.append(item)
        cleaned["alignment"] = rows
    diff = cleaned.get("diff")
    if isinstance(diff, dict):
        diff = dict(diff)
        segments = diff.get("segments")
        if isinstance(segments, list):
            rows = []
            for item in segments:
                if isinstance(item, dict):
                    row = dict(item)
                    # ``text`` / ``rewritten`` are displayed humanized output;
                    # ``original`` is the source side and stays byte-exact.
                    for key in ("text", "rewritten"):
                        if isinstance(row.get(key), str):
                            row[key] = dash_clean.sanitize_dashes(row[key])
                    rows.append(row)
                else:
                    rows.append(item)
            diff["segments"] = rows
        cleaned["diff"] = diff
    audit = cleaned.get("audit")
    if isinstance(audit, dict):
        audit = dict(audit)
        for key in ("final", "first_rewrite"):
            if isinstance(audit.get(key), str):
                audit[key] = dash_clean.sanitize_dashes(audit[key])
        if isinstance(audit.get("sentences"), list):
            rows = []
            for item in audit["sentences"]:
                if isinstance(item, dict):
                    row = dict(item)
                    for key in ("final", "first"):
                        if isinstance(row.get(key), str):
                            row[key] = dash_clean.sanitize_dashes(row[key])
                    rows.append(row)
                else:
                    rows.append(item)
            audit["sentences"] = rows
        cleaned["audit"] = audit
    if isinstance(cleaned.get("result"), dict):
        # Job GET/poll responses nest the rewrite result under ``result``.
        cleaned["result"] = _clean_humanize_result(cleaned["result"])
    return cleaned


def _words_changed_pct(original: str, rewritten: str) -> int:
    source = [word.lower() for word in _WORD.findall(original)]
    result = [word.lower() for word in _WORD.findall(rewritten)]
    matcher = difflib.SequenceMatcher(None, source, result, autojunk=False)
    unchanged = sum(block.size for block in matcher.get_matching_blocks())
    changed = max(len(source), len(result)) - unchanged
    return min(100, round(100 * changed / max(len(source), 1)))


def _title(text: str) -> str:
    words = text.strip().split()[:8]
    return " ".join(words) or "Untitled document"


def _text_fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _screen_or_422(text: str, request: Request, user: UserContext) -> None:
    verdict = content_policy.screen_text(text)
    if verdict.blocked:
        repository.record_audit(
            actor_user_id=user.id, ip_hash=ip_hash(request),
            action="policy.blocked", target=request.url.path,
            metadata={"categories": list(verdict.categories),
                      "text_sha256": _text_fingerprint(text)},
        )
        raise fail(422, verdict.message, "policy_violation")


def _consume_quota(user: UserContext, text: str, request: Request) -> dict[str, Any]:
    plan = plans.get(user.plan)
    words = len(text.split())
    verdict = repository.consume_words(
        user.id, words,
        daily_limit=int(plan["daily_words"]), monthly_limit=int(plan["monthly_words"]),
    )
    if verdict["allowed"]:
        repository.record_audit(
            actor_user_id=user.id, ip_hash=ip_hash(request),
            action="quota.consumed", target=request.url.path,
            metadata={"words": words, "used_day": verdict["used_day"],
                      "used_month": verdict["used_month"], "plan": plan["name"]},
        )
        return verdict
    reset_at = verdict["reset_day_at"] if verdict.get("exceeded") == "day" else verdict["reset_month_at"]
    try:
        reset_dt = datetime.fromisoformat(reset_at)
        retry_after = max(1, int((reset_dt - datetime.now(timezone.utc)).total_seconds()))
    except ValueError:
        retry_after = 3600
    repository.record_audit(
        actor_user_id=user.id, ip_hash=ip_hash(request),
        action="quota.exceeded", target=request.url.path,
        metadata={"words": words, "plan": plan["name"], "reset_at": reset_at},
    )
    raise HTTPException(
        status_code=429,
        headers={"Retry-After": str(retry_after)},
        detail={"error": {
            "code": "quota_exceeded",
            "message": plans.quota_exceeded_message(plan, reset_at),
            "reset_at": reset_at,
            "plan": plan["name"],
            "used_day": verdict["used_day"],
            "used_month": verdict["used_month"],
            "limit_day": verdict["limit_day"],
            "limit_month": verdict["limit_month"],
        }},
    )


def _locked_for(user: UserContext, requested: list[str] | None) -> list[str]:
    if requested is not None:
        return requested
    return list(load_settings(user.id).get("locked_keywords") or [])


def _run_humanize(
    payload: HumanizeRequest,
    on_progress: Progress | None = None,
    owner_id: str | None = None,
    on_partial: Callable[[str], None] | None = None,
    locked_keywords: list[str] | None = None,
    groq_key: str | None = None,
) -> dict[str, Any]:
    # Locked keywords: an explicit value wins (even []), else the owner's
    # stored Settings (resolved by the caller for durable jobs).
    settings = load_settings(owner_id)
    if locked_keywords is None:
        locked_keywords = (
            payload.locked_keywords
            if payload.locked_keywords is not None
            else list(settings.get("locked_keywords") or [])
        )
    try:
        with groq_client.using_api_key(groq_key):
            result = humanizer.humanize(
                payload.text,
                tone=payload.tone,
                strength=payload.strength,
                variation=payload.variation,
                clean_invisible=payload.clean_invisible,
                replace_dashes=payload.replace_dashes,
                straight_quotes=payload.straight_quotes,
                intensity=payload.intensity,
                locked_keywords=locked_keywords,
                purpose=payload.purpose,
                on_progress=on_progress,
                level=payload.level,
                on_partial=on_partial,
                engine_mode=str(settings.get("engine_mode") or "auto"),
            )
    except ValueError as exc:
        raise fail(422, str(exc), "invalid_input") from exc

    alignment = result["alignment"]
    segments = diff_from_alignment(alignment)
    changed = sum(1 for segment in segments if segment.get("type") == "changed")
    review = sum(
        1
        for segment in segments
        if segment.get("type") == "changed" and segment.get("risk") in {"meaning", "number"}
    )
    document_id = repository.create_document(_title(payload.text)[:200], owner_id=owner_id)
    repository.add_version(document_id, "source", payload.text)
    version_id = repository.add_version(document_id, "humanized", result["text"])

    return {
        "rewritten": result["text"],
        "sentences": result["sentences"],
        "diff": {"segments": segments, "changed": changed, "review": review},
        "style_check": {
            "sentences_restructured": result["summary"]["sentences_restructured"],
            "sentences_total": result["summary"]["sentences_total"],
            "words_changed_pct": _words_changed_pct(payload.text, result["text"]),
        },
        "report": result["report"],
        "audit": result.get("audit", {}),
        "meta": result.get("meta", {"mode": "offline"}),
        "document_id": document_id,
        "version_id": version_id,
    }


@router.post("/humanize")
def create_humanization(
    payload: HumanizeRequest,
    request: Request,
    user: UserContext = Depends(get_current_user),
) -> JSONResponse:
    _screen_or_422(payload.text, request, user)
    _consume_quota(user, payload.text, request)
    body = _run_humanize(
        payload, owner_id=user.id,
        locked_keywords=_locked_for(user, payload.locked_keywords),
        groq_key=user_groq_key(user.id) or None,
    )
    repository.record_audit(
        actor_user_id=user.id, ip_hash=ip_hash(request),
        action="humanize.completed", target=str(body.get("document_id") or ""),
        metadata={"words": len(payload.text.split()),
                  "text_sha256": _text_fingerprint(payload.text)},
    )
    return JSONResponse(body, media_type="application/json; charset=utf-8")


def _job_handler(
    payload: dict[str, Any],
    progress: jobs.Progress,
    partial: jobs.Partial,
    _cancelled: jobs.CancelCheck,
) -> dict[str, Any]:
    data = dict(payload)
    owner_id = str(data.pop("_owner_id", "") or "") or None
    request = HumanizeRequest(**data)
    # Locked keywords were resolved into the payload at submission time; the
    # per-user Groq key is resolved now from encrypted storage (never stored
    # in the job payload).
    return _run_humanize(
        request,
        progress,
        owner_id=owner_id,
        on_partial=partial,
        groq_key=user_groq_key(owner_id) or None,
    )


jobs.register("humanize", _job_handler)


@router.post("/humanize/jobs", status_code=202)
def start_humanization(
    payload: HumanizeRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: UserContext = Depends(get_current_user),
) -> dict[str, Any]:
    _screen_or_422(payload.text, request, user)
    key = (idempotency_key or "").strip() or None
    if key:
        existing = jobs.find_by_idempotency(user.id, key)
        if existing is not None:
            return {"job_id": existing.id, "status": existing.status}
    _consume_quota(user, payload.text, request)
    body = payload.model_dump()
    body["locked_keywords"] = _locked_for(user, payload.locked_keywords)
    body["_owner_id"] = user.id
    job_id = jobs.start(
        payload=body,
        kind="humanize",
        idempotency_key=key,
        owner_id=user.id,
    )
    repository.record_audit(
        actor_user_id=user.id, ip_hash=ip_hash(request),
        action="humanize.job_submitted", target=job_id,
        metadata={"words": len(payload.text.split()),
                  "text_sha256": _text_fingerprint(payload.text),
                  "idempotency_key": bool(key)},
    )
    job = jobs.get(job_id)
    status = job.status if job is not None else "queued"
    return {"job_id": job_id, "status": status}


def _owned_job(job_id: str, user: UserContext) -> jobs.Job:
    job = jobs.get(job_id)
    if job is None or job.owner_id != user.id:
        raise fail(404, "That rewrite job is not available.", "not_found")
    return job


@router.get("/humanize/jobs/{job_id}")
def read_humanization_job(
    job_id: str, user: UserContext = Depends(get_current_user)
) -> dict[str, Any]:
    job = _owned_job(job_id, user)
    body = job.as_dict()
    if bool((job.payload or {}).get("replace_dashes", True)):
        return _clean_humanize_result(body)
    return body


@router.delete("/humanize/jobs/{job_id}")
def cancel_humanization_job(
    job_id: str, request: Request, user: UserContext = Depends(get_current_user)
) -> dict[str, Any]:
    job = _owned_job(job_id, user)
    cancelled = jobs.cancel(job_id)
    current = jobs.get(job_id)
    repository.record_audit(
        actor_user_id=user.id, ip_hash=ip_hash(request),
        action="humanize.job_cancelled", target=job_id,
        metadata={"cancelled": cancelled},
    )
    return {
        "job_id": job_id,
        "cancelled": cancelled,
        "status": current.status if current is not None else job.status,
    }


def _sse_event(event: dict[str, Any]) -> str:
    return (
        f"id: {event['id']}\n"
        f"event: {event['type']}\n"
        f"data: {json.dumps(event['data'], ensure_ascii=False)}\n\n"
    )


@router.get("/humanize/jobs/{job_id}/events")
def stream_humanization_job(
    job_id: str,
    request: Request,
    last_event_id: str | None = Query(default=None),
    last_event_header: str | None = Header(default=None, alias="Last-Event-ID"),
    user: UserContext = Depends(get_current_user),
) -> StreamingResponse:
    job = _owned_job(job_id, user)
    clean_events = bool((job.payload or {}).get("replace_dashes", True))
    try:
        cursor = int((last_event_id or last_event_header or "0").split(":", 1)[0] or 0)
    except ValueError:
        cursor = 0

    def generate():
        nonlocal cursor
        heartbeat = time.time()
        deadline = time.time() + 900
        yield "retry: 1000\n\n"
        while time.time() < deadline:
            batch = jobs.events(job_id, after=cursor)
            for event in batch:
                cursor = int(event["id"])
                data = event.get("data") if isinstance(event.get("data"), dict) else {}
                if clean_events and event["type"] == "partial":
                    data = {
                        **data,
                        "text": dash_clean.sanitize_dashes(str(data.get("text", "") or "")),
                    }
                elif (
                    clean_events
                    and event["type"] == "done"
                    and isinstance(data.get("result"), dict)
                ):
                    data = {**data, "result": _clean_humanize_result(data["result"])}
                yield _sse_event({**event, "data": data})
                if event["type"] in {"done", "error", "cancelled"}:
                    return
            now = time.time()
            if now - heartbeat >= 15:
                heartbeat = now
                yield ": keep-alive\n\n"
            time.sleep(0.2)
            current = jobs.get(job_id)
            if current is None:
                return
            if current.status in {"done", "error", "cancelled"} and not jobs.events(job_id, after=cursor):
                return
        yield "event: timeout\ndata: {\"message\": \"The stream timed out; reconnect with Last-Event-ID.\"}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/humanize/sentence")
def refresh_sentence(
    payload: SentenceRequest,
    request: Request,
    user: UserContext = Depends(get_current_user),
) -> dict[str, Any]:
    _screen_or_422(payload.text, request, user)
    try:
        result = humanizer.humanize_sentence(
            payload.text,
            tone=payload.tone,
            strength=payload.strength,
            replace_dashes=payload.replace_dashes,
            straight_quotes=payload.straight_quotes,
            level=payload.level,
        )
    except ValueError as exc:
        raise fail(422, str(exc), "invalid_input") from exc
    return result


@router.post("/humanize/alternatives")
def sentence_alternatives(
    payload: AlternativesRequest,
    request: Request,
    user: UserContext = Depends(get_current_user),
) -> dict[str, Any]:
    """Ranked, fact-checked alternatives for one sentence, on demand."""
    _screen_or_422(payload.text, request, user)
    locked_keywords = _locked_for(user, payload.locked_keywords)
    try:
        with groq_client.using_api_key(user_groq_key(user.id) or None):
            return alternatives.generate(
                payload.text,
                intent=payload.intent,
                tone=payload.tone,
                strength=payload.strength,
                purpose=payload.purpose,
                locked_keywords=locked_keywords,
                limit=payload.limit,
            )
    except ValueError as exc:
        raise fail(422, str(exc), "invalid_input") from exc


@router.post("/feedback", status_code=201)
def record_feedback(
    payload: FeedbackRequest,
    user: UserContext = Depends(get_current_user),
) -> dict[str, Any]:
    feedback_id = repository.add_feedback(
        version_id=payload.version_id,
        sentence_idx=payload.sentence_idx,
        action=payload.action,
        source_text=payload.source_text,
        final_text=payload.final_text,
        operation=payload.operation,
        owner_id=user.id,
    )
    saved = False
    # Example pairs feed later prompts, so for hosted accounts they require
    # the account's explicit training consent (off by default). Local mode
    # keeps its explicit-accept behaviour on the operator's own machine.
    may_save_example = user.training_consent or user.provider in {"local", "token"}
    if may_save_example and payload.action in {"accepted", "edited"} and payload.final_text.strip():
        if payload.source_text.strip():
            repository.add_example_pair(
                tone=payload.tone,
                strength=payload.strength,
                operation=payload.operation,
                source_text=payload.source_text,
                rewritten_text=payload.final_text,
                rating=1,
            )
            saved = True
    return {"id": feedback_id, "saved_example": saved}


@router.post("/export")
async def export_text(payload: ExportRequest) -> Response:
    title = (payload.title or "").strip() or "phrasia"
    return Response(
        content=payload.text.encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_filename(title, "txt")}"'},
    )


@router.post("/export/docx")
async def export_document(payload: ExportRequest) -> Response:
    title = (payload.title or "").strip() or "phrasia"
    return Response(
        content=export_docx(payload.text),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{safe_filename(title, "docx")}"'},
    )
