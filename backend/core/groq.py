"""Optional Groq rewrite via urllib only.

The API key is read from GROQ_API_KEY or the local Settings file and the
model from GROQ_MODEL (default openai/gpt-oss-120b). The key is sent only
in the Authorization header and is never logged or returned.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

from backend.core.ai import AiRewriteFailed

DEFAULT_MODEL = "openai/gpt-oss-120b"
# Free-plan limits are per model, so a second model is a real second bucket.
FALLBACK_MODELS = ("qwen/qwen3.8-27b", "openai/gpt-oss-20b")
_TPM = 8000
_MAX_WAIT = 20.0
_WINDOW: list[tuple[float, int]] = []
_LAST_MODEL = ""
_BASE_URL = os.environ.get("PHRASIA_GROQ_URL", "https://api.groq.com/openai/v1").rstrip("/")
_USER_AGENT = "Phrasia/0.2.0"  # Groq's edge blocks urllib's default signature.


def _urlopen(request: urllib.request.Request, timeout: float = 60.0):
    return urllib.request.urlopen(request, timeout=timeout)


def _stored_api_key() -> str:
    """Read the user-entered key from the local settings file (never logged)."""
    try:
        from backend.config import DATA_DIR

        data = json.loads((DATA_DIR / "settings.json").read_text(encoding="utf-8"))
    except Exception:
        return ""
    text = str(data.get("groq_api_key", "")).strip() if isinstance(data, dict) else ""
    if not text or len(text) > 200 or any(ch.isspace() for ch in text):
        return ""
    return text


def api_key() -> str:
    """Env var wins; otherwise the key saved in Settings (local file only)."""
    return os.environ.get("GROQ_API_KEY", "").strip() or _stored_api_key()


def configured() -> bool:
    if os.environ.get("PHRASIA_GROQ", "").lower() in {"off", "0", "no"}:
        return False
    return bool(api_key())


def model_name() -> str:
    text = os.environ.get("GROQ_MODEL", "").strip()
    return text if re.fullmatch(r"[A-Za-z0-9][\w:./-]{0,119}", text) else DEFAULT_MODEL


def last_model() -> str:
    """The model that actually answered last, for an honest UI note."""
    return _LAST_MODEL or model_name()


def model_chain() -> list[str]:
    """Models to try in order. GROQ_MODEL pins a single one."""
    if os.environ.get("GROQ_MODEL", "").strip():
        return [model_name()]
    chain = [DEFAULT_MODEL]
    for name in FALLBACK_MODELS:
        if name not in chain:
            chain.append(name)
    return chain


def alternate_model() -> str:
    """A different model for a second opinion, unless GROQ_MODEL pins one."""
    if os.environ.get("GROQ_MODEL", "").strip():
        return model_name()
    return FALLBACK_MODELS[0]


def _pacing_enabled() -> bool:
    return os.environ.get("PHRASIA_GROQ_PACE", "1").lower() not in {"0", "off", "no"}


def _estimate_tokens(*texts: str) -> int:
    return sum(max(1, len(text) // 4) for text in texts)


def _record_usage(tokens: int) -> None:
    if tokens > 0:
        _WINDOW.append((time.monotonic(), int(tokens)))


def _wait_seconds(tokens: int) -> float:
    """Seconds to wait so the free plan's 8,000 tokens/minute is not exceeded."""
    if not _pacing_enabled():
        return 0.0
    now = time.monotonic()
    while _WINDOW and now - _WINDOW[0][0] >= 60:
        _WINDOW.pop(0)
    used = sum(count for _stamp, count in _WINDOW)
    cap = _TPM * 0.92
    if used + tokens <= cap:
        return 0.0
    freed = 0
    wait = 0.0
    for stamp, count in _WINDOW:
        freed += count
        wait = max(wait, 60 - (now - stamp))
        if used - freed + tokens <= cap:
            break
    return max(0.0, wait)


_STATUS_CACHE: dict[str, tuple[float, bool, str]] = {}


def check_working(*, timeout: float = 5.0) -> dict[str, Any]:
    """Live reachability probe for the UI status dot (cached for 60 seconds)."""
    if os.environ.get("PHRASIA_GROQ", "").lower() in {"off", "0", "no"}:
        return {"configured": False, "working": False, "state": "not_configured",
                "model": model_name(), "detail": "Groq mode is turned off."}
    key = api_key()
    if not key:
        return {"configured": False, "working": False, "state": "not_configured",
                "model": model_name(), "detail": "No Groq API key is set."}
    cache_key = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
    cached = _STATUS_CACHE.get(cache_key)
    if cached and time.monotonic() - cached[0] < 60:
        _ts, working, detail = cached
        return {"configured": True, "working": working,
                "state": "working" if working else "not_working",
                "model": model_name(), "detail": detail}
    request = urllib.request.Request(
        f"{_BASE_URL}/models",
        headers={
            "Authorization": f"Bearer {key}",
            "Accept": "application/json",
            "User-Agent": _USER_AGENT,
        },
        method="GET",
    )
    try:
        with _urlopen(request, timeout=timeout) as response:
            response.read()
        working, detail = True, "Groq API is reachable."
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            working, detail = True, "Groq API is reachable (rate limited right now)."
        elif exc.code == 401:
            working, detail = False, "Groq rejected the API key."
        elif exc.code == 403:
            working, detail = False, "Groq blocked the request (HTTP 403)."
        else:
            working, detail = False, f"Groq returned HTTP {exc.code}."
    except Exception:
        working, detail = False, "Groq API is not reachable."
    _STATUS_CACHE[cache_key] = (time.monotonic(), working, detail)
    return {"configured": True, "working": working,
            "state": "working" if working else "not_working",
            "model": model_name(), "detail": detail}


def chat(
    system: str, user: str, *, timeout: float = 60.0, model: str | None = None
) -> str:
    """One chat completion. Raises AiRewriteFailed with a user-facing reason.

    Waits for the free plan's token window, and tries another model when a
    model's bucket is exhausted (the limits are per model). Pass ``model`` to
    pin one model for this call.
    """
    global _LAST_MODEL
    key = api_key()
    if not key:
        raise AiRewriteFailed("no API key is set")
    estimate = _estimate_tokens(system, user) + 600
    chain = [model] if model else model_chain()
    # One extra try on the first model after a short wait, in case the window
    # has rolled over by then.
    attempts = chain + chain[:1]
    last_wait = ""
    pending_wait = 0.0
    for position, model in enumerate(attempts):
        wait = pending_wait or _wait_seconds(estimate)
        pending_wait = 0.0
        if wait > _MAX_WAIT:
            raise AiRewriteFailed(
                f"the free-plan rate limit was reached. Try again in {int(wait) + 1} seconds."
            )
        if wait > 0:
            time.sleep(wait)
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.7,
        }
        request = urllib.request.Request(
            f"{_BASE_URL}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": _USER_AGENT,
            },
            method="POST",
        )
        try:
            with _urlopen(request, timeout=timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                retry_after = exc.headers.get("retry-after") if exc.headers else None
                if retry_after:
                    last_wait = f" Try again in {retry_after} seconds."
                    if position >= len(chain) - 1:
                        try:
                            pending_wait = min(float(retry_after), _MAX_WAIT)
                        except ValueError:
                            pending_wait = 0.0
                if position < len(attempts) - 1:
                    continue
                raise AiRewriteFailed(
                    "the free-plan rate limit was reached." + last_wait
                ) from exc
            if exc.code == 401:
                raise AiRewriteFailed("the API key was rejected") from exc
            raise AiRewriteFailed(f"the API returned HTTP {exc.code}") from exc
        except Exception:
            raise AiRewriteFailed(
                "the API was not reachable (check the internet connection)"
            ) from None
        try:
            data = json.loads(raw.decode("utf-8"))
            content = str(data["choices"][0]["message"]["content"]).strip()
        except Exception:
            raise AiRewriteFailed("the API returned an unexpected response") from None
        if not content:
            raise AiRewriteFailed("the API returned an empty response")
        usage = data.get("usage") if isinstance(data, dict) else None
        used = int(usage.get("total_tokens", 0)) if isinstance(usage, dict) else 0
        _record_usage(used or estimate)
        _LAST_MODEL = model
        return content
    raise AiRewriteFailed("the free-plan rate limit was reached." + last_wait)
