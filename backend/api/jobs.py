"""Durable, cancellable rewrite jobs with a replayable event log.

The queue lives in the same SQLite database as the rest of Phrasia. A job row
survives a process restart; ``start_workers`` requeues anything that was
running and dispatches queued work to a configurable thread pool. Each job has
an append-only ``job_events`` log so the SSE endpoint can replay progress and
partial results after a reconnect (``Last-Event-ID``).

This replaces the old in-memory dict. The public functions (``start``,
``get``) keep their shape so routes and tests did not need a new facade.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from fastapi import HTTPException

from backend.db.repository import _db

logger = logging.getLogger(__name__)

Progress = Callable[[str, int, int, str], None]
Partial = Callable[[str], None]
CancelCheck = Callable[[], bool]
Handler = Callable[[dict[str, Any], Progress, Partial, CancelCheck], dict[str, Any]]

_TTL_SECONDS = 900
_MAX_JOBS = 40
_MAX_WORKERS = max(1, int(os.environ.get("PHRASIA_MAX_WORKERS", "2")))
# Jobs that may sit queued or running at once; beyond this requests get 429.
_MAX_ACTIVE_JOBS = max(1, int(os.environ.get("PHRASIA_MAX_ACTIVE_JOBS", "8")))
_MAX_ATTEMPTS = max(1, int(os.environ.get("PHRASIA_JOB_ATTEMPTS", "3")))

_EXECUTOR = ThreadPoolExecutor(max_workers=_MAX_WORKERS, thread_name_prefix="phrasia-job")
_HANDLERS: dict[str, Handler] = {}
_RUNNERS: dict[str, Callable[[Progress], dict[str, Any]]] = {}
_ACTIVE: set[str] = set()
_LOCK = threading.Lock()
_STARTED = False


class JobCancelled(Exception):
    """Raised inside a handler when the user cancels a running job."""


class Job:
    """Read-only view of one row; ``as_dict`` matches the old job payload."""

    def __init__(self, row: dict[str, Any]) -> None:
        self.id = str(row["id"])
        self.kind = str(row.get("kind") or "humanize")
        self.status = str(row.get("status") or "queued")
        self.stage = str(row.get("stage") or "queued")
        self.current = int(row.get("current") or 0)
        self.total = int(row.get("total") or 0)
        self.message = str(row.get("message") or "")
        self.error = row.get("error")
        self.code = str(row.get("code") or "")
        self.attempts = int(row.get("attempts") or 0)
        self.max_attempts = int(row.get("max_attempts") or _MAX_ATTEMPTS)
        self.partial_text = str(row.get("partial_text") or "")
        self.owner_id = str(row.get("owner_id") or "")
        self.created_at = float(row.get("created_at") or 0)
        self.updated_at = float(row.get("updated_at") or 0)
        try:
            self.payload = json.loads(row.get("payload") or "{}")
        except (TypeError, json.JSONDecodeError):
            self.payload = {}
        result = row.get("result")
        self.result: dict[str, Any] | None = json.loads(result) if result else None

    def as_dict(self, *, include_result: bool = True) -> dict[str, Any]:
        body: dict[str, Any] = {
            "job_id": self.id,
            "kind": self.kind,
            "status": self.status,
            "stage": self.stage,
            "current": self.current,
            "total": self.total,
            "message": self.message,
            "error": self.error,
            "code": self.code,
            "attempts": self.attempts,
            "max_attempts": self.max_attempts,
            "partial": self.partial_text,
        }
        if include_result and self.result is not None:
            body["result"] = self.result
        return body


def register(kind: str, handler: Handler) -> None:
    """Register the durable handler for a job kind."""
    _HANDLERS[str(kind)] = handler


def _now() -> float:
    return time.time()


def _append_event(conn: Any, job_id: str, event_type: str, data: dict[str, Any]) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 AS seq FROM job_events WHERE job_id = ?",
        (job_id,),
    ).fetchone()
    seq = int(row["seq"])
    conn.execute(
        "INSERT INTO job_events (job_id, seq, type, data, created_at) VALUES (?, ?, ?, ?, ?)",
        (job_id, seq, event_type, json.dumps(data, ensure_ascii=False), _now()),
    )
    return seq


def _row(job_id: str) -> dict[str, Any] | None:
    with _db() as conn:
        row = conn.execute("SELECT * FROM job_queue WHERE id = ?", (job_id,)).fetchone()
    return dict(row) if row is not None else None


def _active_count(conn: Any) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM job_queue WHERE status IN ('queued', 'running')"
    ).fetchone()
    return int(row["n"])


def _prune(conn: Any) -> None:
    cutoff = _now() - _TTL_SECONDS
    stale = [
        str(row["id"])
        for row in conn.execute(
            "SELECT id FROM job_queue WHERE status NOT IN ('queued', 'running')"
            " AND updated_at < ?",
            (cutoff,),
        ).fetchall()
    ]
    for job_id in stale:
        conn.execute("DELETE FROM job_events WHERE job_id = ?", (job_id,))
        conn.execute("DELETE FROM job_queue WHERE id = ?", (job_id,))
    finished = [
        str(row["id"])
        for row in conn.execute(
            "SELECT id FROM job_queue WHERE status NOT IN ('queued', 'running')"
            " ORDER BY created_at"
        ).fetchall()
    ]
    excess = len(finished) - max(0, _MAX_JOBS - _MAX_ACTIVE_JOBS)
    for job_id in finished[: max(0, excess)]:
        conn.execute("DELETE FROM job_events WHERE job_id = ?", (job_id,))
        conn.execute("DELETE FROM job_queue WHERE id = ?", (job_id,))


def _set(job_id: str, **fields: Any) -> None:
    if not fields:
        return
    fields["updated_at"] = _now()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [job_id]
    with _db() as conn:
        conn.execute(f"UPDATE job_queue SET {assignments} WHERE id = ?", values)


def _cancelled(job_id: str) -> bool:
    row = _row(job_id)
    return bool(row and row.get("cancel_requested"))


def _progress(job_id: str) -> Progress:
    def emit(stage: str, current: int, total: int, message: str) -> None:
        if _cancelled(job_id):
            raise JobCancelled
        _set(
            job_id,
            status="running",
            stage=str(stage),
            current=int(current),
            total=int(total),
            message=str(message),
        )
        with _db() as conn:
            _append_event(conn, job_id, "progress", {
                "stage": str(stage),
                "current": int(current),
                "total": int(total),
                "message": str(message),
            })

    return emit


def _partial(job_id: str) -> Partial:
    def emit(text: str) -> None:
        if _cancelled(job_id):
            raise JobCancelled
        _set(job_id, partial_text=str(text or ""))
        with _db() as conn:
            _append_event(conn, job_id, "partial", {"text": str(text or "")})

    return emit


def _run(job_id: str) -> None:
    row = _row(job_id)
    if row is None or row.get("status") in {"done", "error", "cancelled"}:
        with _LOCK:
            _ACTIVE.discard(job_id)
        return
    attempts = int(row.get("attempts") or 0) + 1
    max_attempts = int(row.get("max_attempts") or _MAX_ATTEMPTS)
    _set(job_id, status="running", stage="starting", attempts=attempts,
         message="Starting", error=None, code="")
    with _db() as conn:
        _append_event(conn, job_id, "progress", {
            "stage": "starting", "current": 0, "total": 0,
            "message": "Starting", "attempt": attempts,
        })
    handler = _HANDLERS.get(str(row.get("kind") or "humanize"))
    runner = _RUNNERS.get(job_id)
    try:
        payload = json.loads(row.get("payload") or "{}")
    except json.JSONDecodeError:
        payload = {}
    try:
        if _cancelled(job_id):
            raise JobCancelled
        if runner is not None:
            result = runner(_progress(job_id))
        elif handler is not None:
            result = handler(
                payload if isinstance(payload, dict) else {},
                _progress(job_id),
                _partial(job_id),
                lambda: _cancelled(job_id),
            )
        else:
            raise RuntimeError("No handler is registered for this job kind.")
        _set(
            job_id,
            status="done",
            stage="done",
            message="Rewrite complete",
            current=1,
            total=1,
            result=json.dumps(result, ensure_ascii=False),
        )
        with _db() as conn:
            _append_event(conn, job_id, "done", {"result": result})
    except JobCancelled:
        _set(job_id, status="cancelled", stage="cancelled",
             message="Rewrite cancelled", code="cancelled")
        with _db() as conn:
            _append_event(conn, job_id, "cancelled", {"message": "Rewrite cancelled"})
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        error = detail.get("error") if isinstance(detail, dict) else None
        message = str(error.get("message") if isinstance(error, dict) else "Request failed.")
        code = str(error.get("code") if isinstance(error, dict) else "request_failed")
        _set(job_id, status="error", stage="error", message="Rewrite failed",
             error=message, code=code)
        with _db() as conn:
            _append_event(conn, job_id, "error", {"message": message, "code": code})
    except ValueError as exc:
        _set(job_id, status="error", stage="error", message="Rewrite failed",
             error=str(exc) or "Invalid input provided.", code="invalid_input")
        with _db() as conn:
            _append_event(conn, job_id, "error", {
                "message": str(exc) or "Invalid input provided.",
                "code": "invalid_input",
            })
    except Exception as exc:  # unexpected: retry, then surface a local error
        logger.exception("Humanize job failed", extra={"job_id": job_id})
        if attempts < max_attempts:
            _set(job_id, status="queued", stage="retry",
                 message=f"Retrying after an error ({attempts}/{max_attempts})",
                 error=None, code="")
            with _db() as conn:
                _append_event(conn, job_id, "retry", {
                    "attempt": attempts, "max_attempts": max_attempts,
                    "message": "Retrying after an error",
                })
            time.sleep(min(2.0, 0.25 * attempts))
            _EXECUTOR.submit(_run, job_id)
        else:
            message = "The local engine could not finish this request."
            _set(job_id, status="error", stage="error", message="Rewrite failed",
                 error=message, code="local_error")
            with _db() as conn:
                _append_event(conn, job_id, "error", {
                    "message": message, "code": "local_error",
                    "detail": f"{type(exc).__name__}: {exc}"[:300],
                })
    finally:
        # A retry keeps the job active and keeps its runner; only a terminal
        # state releases both. (The row may be gone after a test reset.)
        try:
            current = _row(job_id)
        except Exception:
            current = None
        if current is None or current.get("status") in {"done", "error", "cancelled"}:
            with _LOCK:
                _ACTIVE.discard(job_id)
                _RUNNERS.pop(job_id, None)


def start(
    runner: Callable[[Progress], dict[str, Any]] | None = None,
    *,
    payload: dict[str, Any] | None = None,
    kind: str = "humanize",
    idempotency_key: str | None = None,
    owner_id: str | None = None,
) -> str:
    """Queue a job and return its id. Duplicate keys return the first id."""
    if not owner_id:
        from backend.config import local_owner_id

        owner_id = local_owner_id()
    _ensure_started()
    with _db() as conn:
        _prune(conn)
        if idempotency_key:
            existing = conn.execute(
                "SELECT id, status FROM job_queue WHERE owner_id = ? AND idempotency_key = ?",
                (owner_id, idempotency_key),
            ).fetchone()
            if existing is not None:
                return str(existing["id"])
        if _active_count(conn) >= _MAX_ACTIVE_JOBS:
            raise HTTPException(
                status_code=429,
                detail={
                    "error": {
                        "code": "rate_limited",
                        "message": "Too many concurrent jobs. Please try again later.",
                    }
                },
            )
        job_id = uuid.uuid4().hex
        now = _now()
        conn.execute(
            "INSERT INTO job_queue (id, kind, status, stage, message, payload,"
            " idempotency_key, owner_id, max_attempts, created_at, updated_at)"
            " VALUES (?, ?, 'queued', 'queued', 'Waiting to start', ?, ?, ?, ?, ?, ?)",
            (
                job_id,
                str(kind),
                json.dumps(payload or {}, ensure_ascii=False),
                idempotency_key,
                owner_id,
                _MAX_ATTEMPTS,
                now,
                now,
            ),
        )
        _append_event(conn, job_id, "queued", {"message": "Waiting to start"})
    if runner is not None:
        _RUNNERS[job_id] = runner
    with _LOCK:
        _ACTIVE.add(job_id)
    _EXECUTOR.submit(_run, job_id)
    return job_id


def get(job_id: str) -> Job | None:
    row = _row(job_id)
    return Job(row) if row is not None else None


def find_by_idempotency(owner_id: str, idempotency_key: str) -> Job | None:
    """Return the existing job for (owner, key) without creating anything."""
    if not idempotency_key:
        return None
    with _db() as conn:
        row = conn.execute(
            "SELECT * FROM job_queue WHERE owner_id = ? AND idempotency_key = ?",
            (owner_id, idempotency_key),
        ).fetchone()
    return Job(dict(row)) if row is not None else None


def events(job_id: str, after: int = 0) -> list[dict[str, Any]]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT seq, type, data, created_at FROM job_events"
            " WHERE job_id = ? AND seq > ? ORDER BY seq",
            (job_id, int(after)),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        try:
            data = json.loads(row["data"])
        except json.JSONDecodeError:
            data = {}
        out.append({
            "id": int(row["seq"]),
            "type": str(row["type"]),
            "data": data,
            "created_at": float(row["created_at"]),
        })
    return out


def cancel(job_id: str) -> bool:
    row = _row(job_id)
    if row is None:
        return False
    if row.get("status") in {"done", "error", "cancelled"}:
        return False
    if row.get("status") == "queued":
        _set(job_id, status="cancelled", stage="cancelled",
             message="Rewrite cancelled", code="cancelled")
        with _db() as conn:
            _append_event(conn, job_id, "cancelled", {"message": "Rewrite cancelled"})
        return True
    _set(job_id, cancel_requested=1, message="Cancelling")
    with _db() as conn:
        _append_event(conn, job_id, "cancelling", {"message": "Cancelling"})
    return True


def start_workers() -> None:
    """Recover durable work after a restart and start dispatching."""
    _ensure_started(force_recover=True)


def _ensure_started(force_recover: bool = False) -> None:
    global _STARTED
    with _LOCK:
        already = _STARTED
        _STARTED = True
    if already and not force_recover:
        return
    with _db() as conn:
        conn.execute(
            "UPDATE job_queue SET status = 'queued', stage = 'queued',"
            " message = 'Recovered after restart' WHERE status = 'running'"
        )
        rows = conn.execute(
            "SELECT id FROM job_queue WHERE status = 'queued' ORDER BY created_at"
        ).fetchall()
    for row in rows:
        job_id = str(row["id"])
        with _LOCK:
            if job_id in _ACTIVE:
                continue
            _ACTIVE.add(job_id)
        _EXECUTOR.submit(_run, job_id)
