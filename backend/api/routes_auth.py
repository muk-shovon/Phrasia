"""Authentication endpoints: password/JWT accounts and OIDC login.

Access tokens are short-lived JWTs; refresh tokens are opaque values whose
SHA-256 hashes live in the ``sessions`` table (revocable server-side) and
are delivered as httpOnly cookies. Bearer tokens remain accepted for API
clients. This module never stores a client-side secret and never treats
anything stored in the browser as the security boundary.
"""
from __future__ import annotations

import hmac
import os
import secrets
import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse

from backend import auth as auth_module
from backend.api.deps import get_current_user, ip_hash
from backend.api.errors import fail
from backend.api.schemas import LoginRequest, RegisterRequest
from backend.auth import UserContext
from backend.config import auth_mode
from backend.db import repository

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _cookie_secure(request: Request) -> bool:
    if os.environ.get("PHRASIA_COOKIE_SECURE", "").strip().lower() in {"1", "true", "yes"}:
        return True
    return request.url.scheme == "https"


def _set_session_cookies(response: Response, request: Request, user: UserContext) -> str:
    access = auth_module.create_access_token(user)
    refresh, refresh_hash = auth_module.new_refresh_token()
    repository.create_session(
        session_id=uuid.uuid4().hex,
        user_id=user.id,
        refresh_hash=refresh_hash,
        expires_at=time.time() + auth_module.refresh_ttl_seconds(),
    )
    secure = _cookie_secure(request)
    response.set_cookie(
        "access_token", access, httponly=True, secure=secure, samesite="lax",
        path="/api", max_age=auth_module.access_token_ttl_seconds(),
    )
    response.set_cookie(
        "refresh_token", refresh, httponly=True, secure=secure, samesite="lax",
        path="/api/auth", max_age=auth_module.refresh_ttl_seconds(),
    )
    return access


def _clear_cookies(response: Response) -> None:
    response.delete_cookie("access_token", path="/api")
    response.delete_cookie("refresh_token", path="/api/auth")


def _rate_limited(request: Request, bucket: str, limit: int, window: int = 60) -> None:
    verdict = repository.rate_limit_hit(
        f"{bucket}:{ip_hash(request)}", limit=limit, window_seconds=window
    )
    if not verdict["allowed"]:
        raise HTTPException(
            status_code=429,
            headers={"Retry-After": str(max(1, int(verdict["reset_at"] - time.time())))},
            detail={"error": {
                "code": "rate_limited",
                "message": "Too many authentication attempts. Please try again shortly.",
            }},
        )


def _require_jwt_mode() -> None:
    if auth_mode() != "jwt":
        raise fail(
            409,
            "Password accounts are not enabled. Set PHRASIA_AUTH_MODE=jwt "
            "(with PHRASIA_JWT_SECRET) or use the configured OIDC provider.",
            "auth_mode_unsupported",
        )


@router.post("/register", status_code=201)
def register(payload: RegisterRequest, request: Request, response: Response) -> dict[str, Any]:
    _require_jwt_mode()
    _rate_limited(request, "auth-register", 5)
    email = payload.email.strip().lower()
    if "@" not in email or "." not in email.rsplit("@", 1)[-1]:
        raise fail(422, "Enter a valid email address.", "invalid_input")
    if repository.get_user_by_email(email) is not None:
        raise fail(409, "An account with this email already exists.", "email_taken")
    admin_email = os.environ.get("PHRASIA_ADMIN_EMAIL", "").strip().lower()
    row = repository.create_user(
        user_id=uuid.uuid4().hex,
        email=email,
        password_hash=auth_module.hash_password(payload.password),
        auth_provider="password",
        display_name=payload.display_name.strip(),
        is_admin=bool(admin_email and email == admin_email),
    )
    if row is None:
        raise fail(409, "An account with this email already exists.", "email_taken")
    user = auth_module.user_from_row(row, mode="jwt")
    access = _set_session_cookies(response, request, user)
    repository.record_audit(
        actor_user_id=user.id, ip_hash=ip_hash(request),
        action="auth.register", target=user.id,
    )
    return {"access_token": access, "token_type": "bearer", "user": user.public_dict()}


@router.post("/login")
def login(payload: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
    _require_jwt_mode()
    _rate_limited(request, "auth-login", 10)
    email = payload.email.strip().lower()
    row = repository.get_user_by_email(email)
    if row is None or not auth_module.verify_password(payload.password, row.get("password_hash")):
        repository.record_audit(
            actor_user_id="", ip_hash=ip_hash(request),
            action="auth.login_failed", target=email,
        )
        raise fail(401, "Email or password is incorrect.", "invalid_credentials")
    user = auth_module.user_from_row(row, mode="jwt")
    access = _set_session_cookies(response, request, user)
    repository.record_audit(
        actor_user_id=user.id, ip_hash=ip_hash(request),
        action="auth.login", target=user.id,
    )
    return {"access_token": access, "token_type": "bearer", "user": user.public_dict()}


@router.post("/refresh")
def refresh(request: Request, response: Response) -> dict[str, Any]:
    _rate_limited(request, "auth-refresh", 30)
    token = request.cookies.get("refresh_token") or ""
    if not token:
        raise fail(401, "No refresh session is available.", "unauthorized")
    refresh_hash = auth_module.hash_refresh_token(token)
    session = repository.get_session_by_hash(refresh_hash)
    if (
        session is None or session.get("revoked")
        or float(session.get("expires_at") or 0) <= time.time()
    ):
        raise fail(401, "This session has expired. Sign in again.", "session_expired")
    row = repository.get_user(str(session["user_id"]))
    if row is None:
        raise fail(401, "This account no longer exists.", "unauthorized")
    # Rotate: the presented refresh token is single-use.
    repository.revoke_session_by_hash(refresh_hash)
    user = auth_module.user_from_row(row)
    access = _set_session_cookies(response, request, user)
    return {"access_token": access, "token_type": "bearer", "user": user.public_dict()}


@router.post("/logout")
def logout(request: Request, response: Response) -> dict[str, Any]:
    token = request.cookies.get("refresh_token") or ""
    if token:
        repository.revoke_session_by_hash(auth_module.hash_refresh_token(token))
    _clear_cookies(response)
    return {"logged_out": True}


@router.get("/me")
def me(user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    subscription = repository.get_subscription(user.id) or {}
    return {
        "user": user.public_dict(),
        "subscription": {
            "provider": subscription.get("provider") or "none",
            "status": subscription.get("status") or "free",
            "plan": user.plan,
            "current_period_end": subscription.get("current_period_end"),
        },
    }


def _oidc_config() -> tuple[str, str, str]:
    issuer = os.environ.get("PHRASIA_OIDC_ISSUER", "").strip().rstrip("/")
    client_id = os.environ.get("PHRASIA_OIDC_CLIENT_ID", "").strip()
    redirect_uri = os.environ.get("PHRASIA_OIDC_REDIRECT_URI", "").strip()
    if not issuer or not client_id or not redirect_uri:
        raise fail(503, "OIDC login is not configured on this deployment.", "auth_not_configured")
    return issuer, client_id, redirect_uri


@router.get("/oidc/authorize")
def oidc_authorize(request: Request) -> RedirectResponse:
    issuer, client_id, redirect_uri = _oidc_config()
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    response = RedirectResponse(
        f"{issuer}/authorize?response_type=code"
        f"&client_id={client_id}&redirect_uri={redirect_uri}"
        f"&scope=openid%20email%20profile&state={state}&nonce={nonce}",
        status_code=302,
    )
    response.set_cookie(
        "oidc_state", state, httponly=True, secure=_cookie_secure(request),
        samesite="lax", path="/api/auth/oidc", max_age=600,
    )
    response.set_cookie(
        "oidc_nonce", nonce, httponly=True, secure=_cookie_secure(request),
        samesite="lax", path="/api/auth/oidc", max_age=600,
    )
    return response


@router.get("/oidc/callback")
def oidc_callback(
    request: Request,
    code: str = Query(default=""),
    state: str = Query(default=""),
) -> Response:
    issuer, client_id, redirect_uri = _oidc_config()
    expected_state = request.cookies.get("oidc_state") or ""
    expected_nonce = request.cookies.get("oidc_nonce") or ""
    if not code or not expected_state or not hmac.compare_digest(state, expected_state):
        raise fail(400, "The provider returned an invalid login response.", "invalid_oauth")
    import httpx

    client_secret = os.environ.get("PHRASIA_OIDC_CLIENT_SECRET", "")
    token_response = httpx.post(
        f"{issuer}/oauth/token",
        data={
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": redirect_uri, "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=15.0,
    )
    if token_response.status_code >= 400:
        raise fail(502, "The provider could not complete login.", "oidc_failed")
    tokens = token_response.json()
    id_token = str(tokens.get("id_token") or "")
    try:
        claims = auth_module.verify_oidc_token(id_token)
    except auth_module.AuthError as exc:
        raise fail(exc.status, exc.message, exc.code) from exc
    if expected_nonce and str(claims.get("nonce") or "") != expected_nonce:
        raise fail(400, "The provider returned an invalid login response.", "invalid_oauth")
    user = auth_module.upsert_oidc_user(claims)
    base = request.url.scheme + "://" + request.url.netloc
    response = RedirectResponse(f"{base}/#/settings?login=ok", status_code=302)
    _set_session_cookies(response, request, user)
    response.delete_cookie("oidc_state", path="/api/auth/oidc")
    response.delete_cookie("oidc_nonce", path="/api/auth/oidc")
    repository.record_audit(
        actor_user_id=user.id, ip_hash=ip_hash(request),
        action="auth.oidc_login", target=user.id,
    )
    return response
