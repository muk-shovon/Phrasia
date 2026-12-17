"""Runtime configuration. Local defaults, no environment secrets."""
from __future__ import annotations

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("PHRASIA_DATA_DIR", str(ROOT_DIR / "data"))).expanduser().resolve()
DB_PATH = Path(os.environ.get("PHRASIA_DB_PATH", str(DATA_DIR / "phrasia.db"))).expanduser().resolve()
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"

MAX_INPUT_CHARS = 200_000
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_WORDS_PER_REQUEST = 5000

# Canonical purpose / register / strength values (see backend/core/ai.py
# for the prompt guidance and the legacy-value mapping).
PURPOSES = (
    "general", "academic", "blog", "business", "email",
    "technical", "personal", "storytelling", "marketing",
    "readme", "design_doc", "code_comment", "slack",
)
REGISTERS = (
    "neutral", "formal", "conversational", "friendly",
    "concise", "direct", "warm",
)
STRENGTHS = ("light", "standard", "deep")


# --- SaaS operating layer (Phase 5) -----------------------------------------
# Auth modes: "local" (loopback single-user, default), "token" (legacy shared
# bearer), "jwt" (built-in email/password issuing HS256 access tokens), and
# "oidc" (external provider, RS256 tokens verified against JWKS). Hosted
# modes are selected explicitly; nothing silently falls back to local.

AUTH_MODES = ("local", "token", "jwt", "oidc")


def auth_mode() -> str:
    mode = os.environ.get("PHRASIA_AUTH_MODE", "").strip().lower()
    if mode in AUTH_MODES:
        return mode
    if os.environ.get("PHRASIA_AUTH_TOKEN", "").strip():
        return "token"
    return "local"


def local_owner_id() -> str:
    return os.environ.get("PHRASIA_LOCAL_OWNER_ID", "local-user").strip() or "local-user"


def jwt_secret() -> str:
    return os.environ.get("PHRASIA_JWT_SECRET", "")


def retention_days() -> int:
    try:
        return max(0, int(os.environ.get("PHRASIA_RETENTION_DAYS", "90")))
    except ValueError:
        return 90


def public_base_url() -> str:
    return os.environ.get("PHRASIA_PUBLIC_BASE_URL", "").strip().rstrip("/")
