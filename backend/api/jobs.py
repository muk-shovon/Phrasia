"""In-memory progress jobs for hosted rewriting.

The synchronous ``/api/humanize`` endpoint stays available for scripts. The
web UI starts a job so it can show which pass is running.
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from fastapi import HTTPException

logger = logging.getLogger(__name__)

JobRunner = Callable[[Callable[[str, int, int, str], None]], dict[str, Any]]

_TTL_SECONDS = 900
_MAX_JOBS = 40
_MAX_WORKERS = max(1, int(os.environ.get("PHRASIA_MAX_WORKERS", "2")))
# Jobs that may sit queued or running at once; beyond this requests get 429.
_MAX_ACTIVE_JOBS = max(1, int(os.environ.get("PHRASIA_MAX_ACTIVE_JOBS", "8")))


class Job:
    def __init__(self) -> None:
        self.id = uuid.uuid4().hex
        self.status = "queued"
        self.stage = "queued"
        self.current = 0
        self.total = 0
        self.message = "Waiting to start"
        self.result: dict[str, Any] | None = None
        self.error: str | None = None
        self.code = ""
        self.created_at = time.time()
        self.updated_at = self.created_at

    def progress(self, stage: str, current: int, total: int, message: str) -> None:
        self.status = "running"
        self.stage = stage
        self.current = int(current)
        self.total = int(total)
        self.message = message
        self.updated_at = time.time()

    def as_dict(self, *, include_result: bool = True) -> dict[str, Any]:
        body: dict[str, Any] = {
            "job_id": self.id,
            "status": self.status,
            "stage": self.stage,
            "current": self.current,
            "total": self.total,
            "message": self.message,
            "error": self.error,
            "code": self.code,
        }
        if include_result and self.result is not None:
            body["result"] = self.result
        return body


_JOBS: dict[str, Job] = {}
_LOCK = threading.Lock()
_EXECUTOR = ThreadPoolExecutor(max_workers=_MAX_WORKERS, thread_name_prefix="humanize")


def _active_count() -> int:
    return sum(1 for job in _JOBS.values() if job.status in {"queued", "running"})


def _prune() -> None:
    now = time.time()
    expired = [
        key for key, job in _JOBS.items()
        if job.status not in {"queued", "running"} and now - job.updated_at > _TTL_SECONDS
    ]
    for key in expired:
        _JOBS.pop(key, None)
    if len(_JOBS) > _MAX_JOBS:
        finished = sorted(
            (key for key, job in _JOBS.items() if job.status not in {"queued", "running"}),
            key=lambda key: _JOBS[key].created_at,
        )
        for key in finished[: max(0, len(_JOBS) - _MAX_JOBS)]:
            _JOBS.pop(key, None)


def start(runner: JobRunner) -> str:
    with _LOCK:
        _prune()
        if _active_count() >= _MAX_ACTIVE_JOBS:
            raise HTTPException(
                status_code=429,
                detail={
                    "error": {
                        "code": "rate_limited",
                        "message": "Too many concurrent jobs. Please try again later.",
                    }
                },
            )
        job = Job()
        _JOBS[job.id] = job

    def work() -> None:
        job.status = "running"
        try:
            job.result = runner(job.progress)
            job.status = "done"
            job.stage = "done"
            job.message = "Rewrite complete"
            job.current = job.total or 1
            job.total = job.total or 1
        except HTTPException as exc:
            # Controlled API errors (e.g. the final changed-coverage gate)
            # must surface their real message, not the generic local error.
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            err = detail.get("error") if isinstance(detail, dict) else None
            job.status = "error"
            job.stage = "error"
            job.message = "Rewrite failed"
            if isinstance(err, dict):
                job.error = str(err.get("message") or "Request failed.")
                job.code = str(err.get("code") or "request_failed")
            else:
                job.error = "Request failed."
                job.code = "request_failed"
        except ValueError as exc:
            job.status = "error"
            job.stage = "error"
            job.message = "Rewrite failed"
            job.error = str(exc) or "Invalid input provided."
            job.code = "invalid_input"
        except Exception:  # unexpected local failures land here
            logger.exception("Humanize job failed", extra={"job_id": job.id})
            job.status = "error"
            job.stage = "error"
            job.message = "Rewrite failed"
            job.error = "The local engine could not finish this request."
            job.code = "local_error"
        finally:
            job.updated_at = time.time()

    _EXECUTOR.submit(work)
    return job.id


def get(job_id: str) -> Job | None:
    with _LOCK:
        _prune()
        return _JOBS.get(job_id)
