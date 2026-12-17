"""Phrasia application entrypoint.

Run locally with:  python run.py
The API is served from /api/* and the built frontend from frontend/dist.
"""
from __future__ import annotations

import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import AsyncIterator

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend import observability
from backend.api import ROUTERS, auth_router, billing_router
from backend.api.deps import ip_hash, require_owner
from backend.config import FRONTEND_DIST, retention_days
from backend.db import repository

observability.configure_logging()
logger = logging.getLogger("phrasia")

# Security headers applied to every response.
SECURE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "X-XSS-Protection": "1; mode=block",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}

# Comma-separated production hostnames; when set, requests with other Host headers are rejected.
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("PHRASIA_ALLOWED_HOSTS", "").split(",")
    if host.strip()
]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    repository.init_db()
    observability.setup_tracing()
    try:
        repository.purge_expired(retention_days())
    except Exception:  # retention must never block startup
        logger.exception("retention purge failed")
    # A durable job may have been running when the process stopped. Requeue it
    # so the queue survives a restart; no job is silently lost.
    from backend.api import jobs
    jobs.start_workers()
    yield


app = FastAPI(
    title="Phrasia",
    version="0.2.0",
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)

if ALLOWED_HOSTS:
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)


def _error_body(code: str, message: str, request_id: str = "") -> dict:
    error: dict = {"code": code, "message": message}
    if request_id:
        error["request_id"] = request_id
    return {"error": error}


def _rate_limit_per_minute() -> int:
    try:
        return max(1, int(os.environ.get("PHRASIA_RATE_LIMIT_PER_MINUTE", "600")))
    except ValueError:
        return 600


def _max_body_bytes() -> int:
    try:
        return max(1024, int(os.environ.get("PHRASIA_MAX_BODY_BYTES", "1000000")))
    except ValueError:
        return 1_000_000


@app.middleware("http")
async def observability_middleware(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
    request.state.request_id = request_id
    started = time.perf_counter()
    path = request.url.path
    is_api = path.startswith("/api/") or path == "/api"
    ip = ip_hash(request)
    status_code = 500
    response = None
    try:
        if is_api and request.method in {"POST", "PUT", "PATCH"}:
            length_header = request.headers.get("content-length")
            if length_header is not None:
                too_big = int(length_header or 0) > _max_body_bytes()
            else:
                too_big = len(await request.body()) > _max_body_bytes()
            if too_big:
                response = JSONResponse(
                    status_code=413,
                    content=_error_body("payload_too_large", "The request body is too large.", request_id),
                )
                status_code = 413
                return _finish(request, response, request_id, ip, started)
        if is_api and path != "/api/health":
            try:
                verdict = repository.rate_limit_hit(
                    f"ip:{ip}", limit=_rate_limit_per_minute(), window_seconds=60
                )
            except Exception:
                logger.exception("rate limit check failed")
                verdict = {"allowed": True, "reset_at": time.time()}
            if not verdict["allowed"]:
                retry_after = max(1, int(float(verdict["reset_at"]) - time.time()))
                reset_iso = datetime.fromtimestamp(
                    float(verdict["reset_at"]), tz=timezone.utc
                ).isoformat()
                body = _error_body(
                    "rate_limited",
                    f"Too many requests. Try again after {reset_iso}. "
                    "Contact support if this persists.",
                    request_id,
                )
                body["error"]["reset_at"] = reset_iso
                response = JSONResponse(
                    status_code=429, content=body,
                    headers={"Retry-After": str(retry_after)},
                )
                status_code = 429
                return _finish(request, response, request_id, ip, started)
        with observability.start_span(f"{request.method} {path}"):
            response = await call_next(request)
        status_code = response.status_code
        return _finish(request, response, request_id, ip, started)
    except Exception as exc:
        duration_ms = (time.perf_counter() - started) * 1000
        user_id = str(getattr(getattr(request, "state", None), "user_id", "") or "")
        route = _route_template(request)
        try:
            repository.add_error_event(
                request_id=request_id, user_id=user_id, route=route,
                error_type=type(exc).__name__, message=str(exc),
            )
            repository.add_request_log(
                request_id=request_id, user_id=user_id, method=request.method,
                route=route, status=500, duration_ms=duration_ms, ip_hash=ip,
            )
        except Exception:
            logger.exception("failed to record request error")
        observability.log_event(
            "request_failed", level=logging.ERROR, request_id=request_id,
            user_id=user_id, method=request.method, route=route,
            status=500, duration_ms=round(duration_ms, 1),
            error_type=type(exc).__name__,
        )
        logger.exception("unhandled request error", extra={
            "extra_fields": {"request_id": request_id, "route": route}
        })
        return JSONResponse(
            status_code=500,
            content=_error_body("internal_error", "Something went wrong on our side.", request_id),
            headers={"X-Request-ID": request_id},
        )


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    return str(template or request.url.path)


def _finish(request, response, request_id: str, ip: str, started: float):
    duration_ms = (time.perf_counter() - started) * 1000
    for key, value in SECURE_HEADERS.items():
        response.headers.setdefault(key, value)
    response.headers.setdefault("X-Request-ID", request_id)
    if request.url.path.startswith("/api/"):
        user_id = str(getattr(getattr(request, "state", None), "user_id", "") or "")
        route = _route_template(request)
        try:
            repository.add_request_log(
                request_id=request_id, user_id=user_id, method=request.method,
                route=route, status=response.status_code,
                duration_ms=duration_ms, ip_hash=ip,
            )
        except Exception:
            logger.exception("failed to record request log")
        observability.log_event(
            "request", request_id=request_id, user_id=user_id,
            method=request.method, route=route, status=response.status_code,
            duration_ms=round(duration_ms, 1),
        )
    return response


for _router in ROUTERS:
    # Auth (login/register) and billing (Stripe webhook) must be reachable
    # without an app session; every other router requires the current user.
    if _router in (auth_router, billing_router):
        app.include_router(_router)
    else:
        app.include_router(_router, dependencies=[Depends(require_owner)])

_ASSETS_DIR = FRONTEND_DIST / "assets"
if _ASSETS_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR)), name="assets")


def _build_hint() -> str:
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<title>Phrasia — frontend not built</title>"
        "<style>body{font-family:system-ui;margin:3rem auto;max-width:38rem;"
        "line-height:1.6;color:#1d2a22}code{background:#eef1ea;padding:.15rem .35rem;"
        "border-radius:.25rem}</style></head><body>"
        "<h1>Frontend not built yet</h1>"
        "<p>The API is running. The web interface needs one build step:</p>"
        "<pre><code>cd frontend\nnpm install\nnpm run build\ncd ..</code></pre>"
        "<p>Then reload this page.</p>"
        "<p>API docs: <a href='/api/docs'>/api/docs</a></p>"
        "</body></html>"
    )


@app.get("/{path:path}", include_in_schema=False)
async def serve_frontend(path: str):
    if path.startswith("api/"):
        raise HTTPException(status_code=404, detail="Not found")

    index = FRONTEND_DIST / "index.html"
    if not index.is_file():
        return HTMLResponse(_build_hint(), status_code=503)

    if path:
        candidate = (FRONTEND_DIST / path).resolve()
        try:
            candidate.relative_to(FRONTEND_DIST.resolve())
        except ValueError:
            raise HTTPException(status_code=404, detail="Not found") from None
        if candidate.is_file():
            return FileResponse(candidate)

    return FileResponse(index)


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PHRASIA_PORT", "8000"))
    uvicorn.run(app, host="127.0.0.1", port=port)
