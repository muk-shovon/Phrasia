"""Phrasia HTTP API routers."""
from __future__ import annotations

from backend.api.routes_account import router as account_router
from backend.api.routes_analysis import router as analysis_router
from backend.api.routes_auth import router as auth_router
from backend.api.routes_billing import router as billing_router
from backend.api.routes_humanize import router as humanize_router
from backend.api.routes_library import router as library_router
from backend.api.routes_meta import router as meta_router
from backend.api.routes_ops import router as ops_router
from backend.api.routes_proofread import router as proofread_router
from backend.api.routes_settings import router as settings_router

ROUTERS = (
    account_router, analysis_router, auth_router, billing_router,
    humanize_router, library_router, meta_router, ops_router,
    proofread_router, settings_router,
)
