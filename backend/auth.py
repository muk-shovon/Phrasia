"""Authentication: local, legacy token, built-in JWT, and OIDC modes.

Modes (``PHRASIA_AUTH_MODE``):

- ``local`` — loopback single-user development. Requests carry a
  configured local user id (``PHRASIA_LOCAL_OWNER_ID``, default
  ``local-user``); there is no shared ``default`` owner anymore.
- ``token`` — the legacy shared bearer (``PHRASIA_AUTH_TOKEN``), kept for
  existing deployments. It maps to one configured operator user.
- ``jwt`` — built-in email/password accounts. Passwords are PBKDF2-HMAC
  hashes; access tokens are short-lived HS256 JWTs signed with
  ``PHRASIA_JWT_SECRET``; refresh tokens are opaque, stored only as SHA-256
  hashes in the ``sessions`` table, and revocable.
- ``oidc`` — an external provider (Clerk/Auth0/any OIDC issuer). Tokens are
  verified as RS256 against the provider JWKS (discovery document under
  ``PHRASIA_OIDC_ISSUER`` or an explicit ``PHRASIA_OIDC_JWKS_URL``).

Hosted modes never silently fall back to local: a missing secret or an
invalid token is an error, not a pass.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Any

from backend.config import auth_mode, jwt_secret, local_owner_id
from backend.db import repository

_PBKDF2_ITERATIONS = 210_000
_JWKS_CACHE: dict[str, Any] = {"url": "", "data": None, "fetched_at": 0.0}


class AuthError(Exception):
    def __init__(self, message: str, code: str = "unauthorized", status: int = 401):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


@dataclass(frozen=True)
class UserContext:
    id: str
    email: str | None
    provider: str
    plan: str = "free"
    is_admin: bool = False
    training_consent: bool = False
    auth_mode: str = "local"

    def public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "email": self.email,
            "provider": self.provider,
            "plan": self.plan,
            "is_admin": self.is_admin,
            "training_consent": self.training_consent,
            "auth_mode": self.auth_mode,
        }


# --- passwords ---------------------------------------------------------------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS
    )
    return "pbkdf2_sha256${}${}${}".format(
        _PBKDF2_ITERATIONS,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        scheme, iterations, salt_b64, digest_b64 = stored.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, int(iterations)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate, expected)


# --- JWT (HS256, pinned alg) --------------------------------------------------

def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padded = text + "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _secret() -> str:
    secret = jwt_secret()
    if len(secret) < 16:
        raise AuthError(
            "PHRASIA_JWT_SECRET must be set (at least 16 characters) in hosted auth mode.",
            "auth_not_configured", 503,
        )
    return secret


def access_token_ttl_seconds() -> int:
    try:
        minutes = int(os.environ.get("PHRASIA_ACCESS_TOKEN_MINUTES", "15"))
    except ValueError:
        minutes = 15
    return max(1, minutes) * 60


def create_access_token(user: UserContext) -> str:
    secret = _secret()
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user.id,
        "email": user.email,
        "provider": user.provider,
        "iat": now,
        "exp": now + access_token_ttl_seconds(),
        "jti": uuid.uuid4().hex,
    }
    signing_input = ".".join([
        _b64url_encode(json.dumps(header, separators=(",", ":")).encode()),
        _b64url_encode(json.dumps(payload, separators=(",", ":")).encode()),
    ])
    signature = hmac.new(
        secret.encode(), signing_input.encode(), hashlib.sha256
    ).digest()
    return f"{signing_input}.{_b64url_encode(signature)}"


def decode_access_token(token: str) -> dict[str, Any]:
    secret = _secret()
    parts = (token or "").split(".")
    if len(parts) != 3:
        raise AuthError("Invalid access token.")
    header_b64, payload_b64, signature_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64))
        payload = json.loads(_b64url_decode(payload_b64))
        signature = _b64url_decode(signature_b64)
    except (ValueError, TypeError) as exc:
        raise AuthError("Invalid access token.") from exc
    if header.get("alg") != "HS256":
        raise AuthError("Invalid access token algorithm.")
    expected = hmac.new(
        secret.encode(), f"{header_b64}.{payload_b64}".encode(), hashlib.sha256
    ).digest()
    if not hmac.compare_digest(signature, expected):
        raise AuthError("Invalid access token signature.")
    if int(payload.get("exp") or 0) <= int(time.time()):
        raise AuthError("Access token expired.", "token_expired")
    if not str(payload.get("sub") or ""):
        raise AuthError("Access token has no subject.")
    return payload


# --- refresh sessions ----------------------------------------------------------

def new_refresh_token() -> tuple[str, str]:
    """Return (opaque token for the client, hash stored in the database)."""
    token = secrets.token_urlsafe(48)
    return token, hash_refresh_token(token)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def refresh_ttl_seconds() -> int:
    try:
        days = int(os.environ.get("PHRASIA_REFRESH_TOKEN_DAYS", "30"))
    except ValueError:
        days = 30
    return max(1, days) * 86400


# --- secret encryption at rest (per-user provider keys) -----------------------
# Encrypt-then-MAC stream construction from HMAC-SHA256 keyed by the app
# secret. This keeps provider keys unreadable in a database dump; rotating
# PHRASIA_JWT_SECRET invalidates stored values (users must re-enter keys).

def encrypt_secret(plaintext: str) -> str:
    secret = _secret().encode()
    nonce = secrets.token_bytes(16)
    data = plaintext.encode("utf-8")
    stream = b"".join(
        hmac.new(secret, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        for counter in range((len(data) // 32) + 1)
    )
    ciphertext = bytes(b ^ s for b, s in zip(data, stream))
    tag = hmac.new(secret, nonce + ciphertext, hashlib.sha256).digest()[:16]
    return "enc1:{}:{}".format(
        base64.b64encode(nonce).decode(),
        base64.b64encode(tag + ciphertext).decode(),
    )


def decrypt_secret(stored: str) -> str:
    if not stored.startswith("enc1:"):
        return stored  # legacy plaintext rows (local file settings) pass through
    secret = _secret().encode()
    try:
        _, nonce_b64, payload_b64 = stored.split(":", 2)
        nonce = base64.b64decode(nonce_b64)
        payload = base64.b64decode(payload_b64)
    except (ValueError, TypeError):
        return ""
    tag, ciphertext = payload[:16], payload[16:]
    expected = hmac.new(secret, nonce + ciphertext, hashlib.sha256).digest()[:16]
    if not hmac.compare_digest(tag, expected):
        return ""
    stream = b"".join(
        hmac.new(secret, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        for counter in range((len(ciphertext) // 32) + 1)
    )
    return bytes(b ^ s for b, s in zip(ciphertext, stream)).decode("utf-8", "replace")


# --- users ---------------------------------------------------------------------

def effective_plan(user_id: str, fallback: str) -> str:
    """Plan from the live subscription, honouring the dunning grace window."""
    subscription = repository.get_subscription(user_id)
    if subscription is None:
        return fallback
    status = str(subscription.get("status") or "")
    if status in {"active", "trialing"}:
        return str(subscription.get("plan") or fallback)
    if status == "past_due":
        try:
            grace = max(0, int(os.environ.get("PHRASIA_DUNNING_GRACE_DAYS", "3")))
        except ValueError:
            grace = 3
        started = subscription.get("dunning_started_at")
        if started is not None and time.time() - float(started) <= grace * 86400:
            return str(subscription.get("plan") or fallback)
        return "free"
    return "free" if status in {"canceled", "cancelled", "incomplete_expired"} else fallback


def user_from_row(row: dict[str, Any], mode: str | None = None) -> UserContext:
    plan = effective_plan(str(row["id"]), str(row.get("plan") or "free"))
    return UserContext(
        id=str(row["id"]),
        email=row.get("email"),
        provider=str(row.get("auth_provider") or "password"),
        plan=plan,
        is_admin=bool(row.get("is_admin")),
        training_consent=bool(row.get("training_consent")),
        auth_mode=mode or auth_mode(),
    )


def ensure_local_user() -> UserContext:
    owner = local_owner_id()
    row = repository.get_user(owner)
    if row is None:
        row = repository.create_user(
            user_id=owner, email=None, password_hash=None,
            auth_provider="local", is_admin=True,
        )
    if row is None:  # created concurrently
        row = repository.get_user(owner)
    assert row is not None
    return user_from_row(row, mode="local")


def ensure_token_user() -> UserContext:
    owner = os.environ.get("PHRASIA_TOKEN_OWNER_ID", "").strip() or local_owner_id()
    plan = os.environ.get("PHRASIA_TOKEN_PLAN", "pro").strip().lower() or "pro"
    row = repository.get_user(owner)
    if row is None:
        row = repository.create_user(
            user_id=owner, email=None, password_hash=None,
            auth_provider="token", is_admin=True,
        )
        if row is not None and plan != "free":
            repository.update_user_plan(owner, plan)
            row = repository.get_user(owner)
    assert row is not None
    return user_from_row(row, mode="token")


def upsert_oidc_user(claims: dict[str, Any]) -> UserContext:
    subject = str(claims.get("sub") or "")
    if not subject:
        raise AuthError("OIDC token has no subject.")
    row = repository.get_user_by_external("oidc", subject)
    if row is None:
        email = str(claims.get("email") or "").strip().lower() or None
        row = repository.create_user(
            user_id=uuid.uuid4().hex, email=email, password_hash=None,
            auth_provider="oidc", external_sub=subject,
            display_name=str(claims.get("name") or "")[:200],
        )
    if row is None:
        row = repository.get_user_by_external("oidc", subject)
    assert row is not None
    return user_from_row(row, mode="oidc")


# --- OIDC RS256 verification ----------------------------------------------------

def _fetch_jwks(url: str) -> dict[str, Any]:
    import httpx

    response = httpx.get(url, timeout=10.0, follow_redirects=True)
    response.raise_for_status()
    data = response.json()
    return data if isinstance(data, dict) else {}


def _jwks_url() -> str:
    explicit = os.environ.get("PHRASIA_OIDC_JWKS_URL", "").strip()
    if explicit:
        return explicit
    issuer = os.environ.get("PHRASIA_OIDC_ISSUER", "").strip().rstrip("/")
    if issuer:
        return f"{issuer}/.well-known/jwks.json"
    raise AuthError("OIDC is not configured (set PHRASIA_OIDC_ISSUER or PHRASIA_OIDC_JWKS_URL).",
                    "auth_not_configured", 503)


def _get_jwks(url: str) -> dict[str, Any]:
    now = time.time()
    if _JWKS_CACHE["url"] == url and _JWKS_CACHE["data"] and now - float(_JWKS_CACHE["fetched_at"]) < 3600:
        return _JWKS_CACHE["data"]  # type: ignore[return-value]
    data = _fetch_jwks(url)
    _JWKS_CACHE.update(url=url, data=data, fetched_at=now)
    return data


_SHA256_DIGESTINFO = bytes.fromhex(
    "3031300d060960864801650304020105000420"
)


def verify_rs256(signing_input: bytes, signature: bytes, jwk: dict[str, Any]) -> bool:
    """Verify an RS256 signature with pure-Python RSA (PKCS#1 v1.5)."""
    try:
        n = int.from_bytes(_b64url_decode(str(jwk["n"])), "big")
        e = int.from_bytes(_b64url_decode(str(jwk["e"])), "big")
    except (KeyError, ValueError):
        return False
    k = (n.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    digest = hashlib.sha256(signing_input).digest()
    expected_tail = _SHA256_DIGESTINFO + digest
    if k < len(expected_tail) + 11:
        return False
    expected = b"\x00\x01" + b"\xff" * (k - len(expected_tail) - 3) + b"\x00" + expected_tail
    decoded = pow(int.from_bytes(signature, "big"), e, n).to_bytes(k, "big")
    return hmac.compare_digest(decoded, expected)


def verify_oidc_token(token: str) -> dict[str, Any]:
    parts = (token or "").split(".")
    if len(parts) != 3:
        raise AuthError("Invalid OIDC token.")
    header_b64, payload_b64, signature_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64))
        claims = json.loads(_b64url_decode(payload_b64))
        signature = _b64url_decode(signature_b64)
    except (ValueError, TypeError) as exc:
        raise AuthError("Invalid OIDC token.") from exc
    if header.get("alg") != "RS256":
        raise AuthError("Invalid OIDC token algorithm.")
    jwks = _get_jwks(_jwks_url())
    keys = [k for k in jwks.get("keys") or [] if isinstance(k, dict)]
    kid = header.get("kid")
    candidates = [k for k in keys if not kid or k.get("kid") == kid]
    signing_input = f"{header_b64}.{payload_b64}".encode()
    if not any(verify_rs256(signing_input, signature, key) for key in candidates):
        raise AuthError("Invalid OIDC token signature.")
    if int(claims.get("exp") or 0) <= int(time.time()):
        raise AuthError("OIDC token expired.", "token_expired")
    issuer = os.environ.get("PHRASIA_OIDC_ISSUER", "").strip().rstrip("/")
    if issuer and str(claims.get("iss") or "").rstrip("/") != issuer:
        raise AuthError("OIDC token issuer mismatch.")
    audience = os.environ.get("PHRASIA_OIDC_CLIENT_ID", "").strip()
    if audience:
        aud = claims.get("aud")
        audiences = aud if isinstance(aud, list) else [aud]
        if audience not in audiences:
            raise AuthError("OIDC token audience mismatch.")
    return claims


def resolve_bearer(token: str | None) -> UserContext:
    """Resolve the current user from a bearer token (or its absence)."""
    mode = auth_mode()
    token = (token or "").strip()
    legacy = os.environ.get("PHRASIA_AUTH_TOKEN", "")
    if mode == "local":
        if token and legacy and hmac.compare_digest(token, legacy):
            return ensure_token_user()
        return ensure_local_user()
    if mode == "token":
        if token and legacy and hmac.compare_digest(token, legacy):
            return ensure_token_user()
        raise AuthError("A valid bearer token is required.")
    if not token:
        raise AuthError("Authentication is required.")
    if mode == "jwt":
        payload = decode_access_token(token)
        row = repository.get_user(str(payload["sub"]))
        if row is None:
            raise AuthError("This account no longer exists.")
        return user_from_row(row, mode="jwt")
    # oidc
    claims = verify_oidc_token(token)
    return upsert_oidc_user(claims)


def resolve_cookie_token(token: str | None) -> UserContext:
    """Resolve a user from the httpOnly access-token cookie (JWT mode)."""
    token = (token or "").strip()
    if not token:
        raise AuthError("Authentication is required.")
    payload = decode_access_token(token)
    row = repository.get_user(str(payload["sub"]))
    if row is None:
        raise AuthError("This account no longer exists.")
    return user_from_row(row, mode=auth_mode())
