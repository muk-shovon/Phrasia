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
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

from backend.core.ai import AiRewriteFailed

DEFAULT_MODEL = "openai/gpt-oss-120b"
# Free-plan limits are per model, so a second model is a real second bucket.
FALLBACK_MODELS = ("qwen/qwen3.8-27b", "openai/gpt-oss-20b")
_TPM = 8000
# Wait out one full per-minute window instead of failing the request: the
# job UI polls for up to ten minutes, and repairs need budget headroom.
_MAX_WAIT = 30.0
# Below this the primary model is preferred over switching models: a couple of
# seconds of pacing is cheaper than a style change mid-document.
_SHORT_WAIT = 5.0
# Above this a pacing estimate is only a guess (stale header snapshot, cached
# daily reset, or a model whose real limit is higher), so the request probes
# the API instead of sleeping. A 429 costs milliseconds; a wrong 30 second
# stall costs the user half a minute on every request.
_PROBE_WAIT = 5.0
# Free-plan limits are per model, so pacing state is kept per model too:
# a full bucket on model A must never delay model B. All windows and
# header snapshots live under _LOCK.
_WINDOWS: dict[str, list[tuple[float, int]]] = {}
_HEADER_STATE: dict[str, tuple[float, float]] = {}  # model -> (remaining, reset_at)
_LAST_MODEL = ""
_LOCK = threading.Lock()
# Per-thread call attribution: job workers run whole documents on one
# thread, so this records exactly which models answered *this* document,
# even when a batch, a repair and a leftover call use different models.
_LOCAL = threading.local()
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


_KEY_OVERRIDE: ContextVar[str | None] = ContextVar("phrasia_groq_key", default=None)


@contextmanager
def using_api_key(key: str | None) -> Iterator[None]:
    """Run provider calls with a per-user key override (hosted mode)."""
    if not key:
        yield
        return
    token = _KEY_OVERRIDE.set(key)
    try:
        yield
    finally:
        _KEY_OVERRIDE.reset(token)


def api_key() -> str:
    """Per-user override wins; then env; then the local Settings file key."""
    override = _KEY_OVERRIDE.get()
    if override:
        return override
    return os.environ.get("GROQ_API_KEY", "").strip() or _stored_api_key()


def configured() -> bool:
    if os.environ.get("PHRASIA_GROQ", "").lower() in {"off", "0", "no"}:
        return False
    return bool(api_key())


def model_name() -> str:
    # Configured in configs/models.yaml (env pins still win). An invalid
    # config file raises instead of silently falling back to constants.
    from backend import model_config

    return model_config.model_name()


def _record_model(model: str) -> None:
    global _LAST_MODEL
    with _LOCK:
        _LAST_MODEL = model
    _LOCAL.model = model
    models = getattr(_LOCAL, "models", None)
    if models is None:
        models = _LOCAL.models = []
    if model not in models:
        models.append(model)


def reset_call_models() -> None:
    """Clear this thread's per-document model attribution (callers: humanize)."""
    _LOCAL.models = []
    _LOCAL.model = ""


def last_models() -> list[str]:
    """Models that answered calls on this thread since the last reset.

    Falls back to the global last model when no per-thread record exists
    (direct ``chat`` callers outside a humanize request).
    """
    models = getattr(_LOCAL, "models", None)
    if models is not None:
        return list(models)
    with _LOCK:
        return [_LAST_MODEL] if _LAST_MODEL else [model_name()]


def last_model() -> str:
    """The model that actually answered last on this thread (compat helper)."""
    local = getattr(_LOCAL, "model", "")
    if local:
        return local
    with _LOCK:
        return _LAST_MODEL or model_name()


def model_chain() -> list[str]:
    """Models to try in order, from configs/models.yaml (GROQ_MODEL pins one)."""
    from backend import model_config

    return model_config.model_chain()


def alternate_model() -> str:
    """A different model for a second opinion, unless GROQ_MODEL pins one."""
    from backend import model_config

    return model_config.alternate_model()


def _pacing_enabled() -> bool:
    return os.environ.get("PHRASIA_GROQ_PACE", "1").lower() not in {"0", "off", "no"}


def _estimate_tokens(*texts: str) -> int:
    return sum(max(1, len(text) // 4) for text in texts)


def _output_estimate(source: str) -> int:
    """Output allowance scaled to the source, not a fixed +600.

    A rewrite of a long batch can run longer than 600 tokens, so the
    estimate grows with the input (capped to keep waits sane).
    """
    source_tokens = _estimate_tokens(source)
    return min(4000, max(600, int(source_tokens * 1.25)))


def _record_usage(tokens: int, model: str | None = None) -> None:
    if tokens > 0:
        name = model or model_name()
        with _LOCK:
            _WINDOWS.setdefault(name, []).append((time.monotonic(), int(tokens)))


def _empty_usage() -> dict[str, Any]:
    return {
        "calls": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "models": [],
    }


def reset_usage() -> None:
    """Clear this thread's token accounting for one document/run."""
    _LOCAL.usage = _empty_usage()


def usage() -> dict[str, Any]:
    """Token usage for the current thread since ``reset_usage``.

    Only successful completions count. When the provider omits ``usage``,
    the local estimate is recorded so cost/telemetry stays honest about
    being an estimate (the runner labels it).
    """
    current = getattr(_LOCAL, "usage", None) or _empty_usage()
    return {
        "calls": int(current.get("calls", 0)),
        "prompt_tokens": int(current.get("prompt_tokens", 0)),
        "completion_tokens": int(current.get("completion_tokens", 0)),
        "total_tokens": int(current.get("total_tokens", 0)),
        "models": list(current.get("models", [])),
    }


def _record_completion_usage(
    prompt_tokens: int, completion_tokens: int, total_tokens: int, model: str
) -> None:
    current = getattr(_LOCAL, "usage", None)
    if current is None:
        current = _LOCAL.usage = _empty_usage()
    current["calls"] = int(current.get("calls", 0)) + 1
    current["prompt_tokens"] = int(current.get("prompt_tokens", 0)) + max(0, prompt_tokens)
    current["completion_tokens"] = int(current.get("completion_tokens", 0)) + max(0, completion_tokens)
    current["total_tokens"] = int(current.get("total_tokens", 0)) + max(0, total_tokens)
    models = current.setdefault("models", [])
    if model not in models:
        models.append(model)


def _note_headers(model: str, headers: Any) -> None:
    """Remember Groq's own remaining/reset values when the headers exist.

    ``x-ratelimit-reset-tokens`` is a Go-style duration ("7.66s",
    "2m59.56s"), not a timestamp. Only the token pair is used because it
    matches the TPM window this module paces against.
    """
    try:
        remaining_raw = headers.get("x-ratelimit-remaining-tokens")
        reset_raw = headers.get("x-ratelimit-reset-tokens")
    except AttributeError:
        return
    if remaining_raw is None or reset_raw is None:
        return
    try:
        remaining = float(str(remaining_raw).strip())
        reset_seconds = _parse_duration(str(reset_raw))
    except ValueError:
        return
    if reset_seconds is None:
        return
    with _LOCK:
        _HEADER_STATE[model] = (remaining, time.monotonic() + reset_seconds)


def _note_request_cap(model: str, headers: Any) -> None:
    """Block a model whose free *daily request* quota is used up.

    Groq's free plan counts requests per model per day, not just tokens per
    minute. Once the counter is zero the model cannot answer again for hours,
    so every further attempt is wasted time. Short per-minute limits are
    ignored here; they are handled by ``retry-after``.
    """
    try:
        remaining = headers.get("x-ratelimit-remaining-requests")
    except AttributeError:
        return
    if remaining is None or str(remaining).strip() != "0":
        return
    seconds = _retry_after_seconds(headers)
    if seconds is None or seconds < _BLOCK_MIN_SECONDS:
        return
    with _LOCK:
        _BLOCKED[model] = time.monotonic() + seconds


def _parse_duration(text: str) -> float | None:
    """Parse Groq's duration strings ("7.66s", "2m59.56s", "1h2m3s")."""
    match = re.fullmatch(
        r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", text.strip()
    )
    if not match or not any(match.groups()):
        return None
    hours = float(match.group(1) or 0)
    minutes = float(match.group(2) or 0)
    seconds = float(match.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def _fresh_header(model: str | None = None) -> bool:
    """True when the provider's token snapshot is unexpired and short-lived.

    Only that kind of snapshot is worth sleeping for: it is the provider's own
    number for a window that resets inside ``_MAX_WAIT``. A daily-cap snapshot
    (hours) is not a wait, it is a hard stop.
    """
    name = model or model_name()
    now = time.monotonic()
    with _LOCK:
        snapshot = _HEADER_STATE.get(name)
    if snapshot is None:
        return False
    _remaining, reset_at = snapshot
    return now < reset_at <= now + _MAX_WAIT


def _wait_seconds(tokens: int, model: str | None = None) -> float:
    """Seconds to wait so the free plan's 8,000 tokens/minute is not exceeded.

    The provider's own header snapshot wins when it is still fresh;
    otherwise a safe local estimate from this model's window is used.
    """
    if not _pacing_enabled():
        return 0.0
    name = model or model_name()
    now = time.monotonic()
    with _LOCK:
        snapshot = _HEADER_STATE.get(name)
        if snapshot is not None:
            remaining, reset_at = snapshot
            if now >= reset_at:
                # Window rolled over; drop the stale snapshot.
                _HEADER_STATE.pop(name, None)
            elif remaining < tokens:
                return max(0.0, reset_at - now)
        window = _WINDOWS.setdefault(name, [])
        while window and now - window[0][0] >= 60:
            window.pop(0)
        used = sum(count for _stamp, count in window)
        cap = _TPM * 0.92
        if used + tokens <= cap:
            return 0.0
        freed = 0
        wait = 0.0
        for stamp, count in window:
            freed += count
            wait = max(wait, 60 - (now - stamp))
            if used - freed + tokens <= cap:
                break
        return max(0.0, wait)


_STATUS_CACHE: dict[str, tuple[float, bool, str]] = {}
# Models whose free daily request quota is used up: model -> unblock time.
# Probing those again cannot succeed, it only burns time and requests.
_BLOCKED: dict[str, float] = {}
_BLOCK_MIN_SECONDS = 300.0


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
    with _LOCK:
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
    with _LOCK:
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
    key = api_key()
    if not key:
        raise AiRewriteFailed("no API key is set")
    estimate = _estimate_tokens(system, user) + _output_estimate(user)
    chain = [model] if model else model_chain()
    now = time.monotonic()
    live = [name for name in chain if _BLOCKED.get(name, 0.0) <= now]
    if not live:
        wait = min(_BLOCKED.get(name, now) for name in chain) - now
        raise AiRewriteFailed(
            "the free-plan daily limit was reached. "
            f"Try again in {int(wait) + 1} seconds."
        )
    chain = live
    if len(chain) > 1:
        # Free-plan limits are per model. Waiting 20-30s for the primary's
        # window while a fallback model has room is the slowest part of a
        # request, so start on a ready model instead of sleeping. A short
        # wait is still taken on the primary to keep the style consistent.
        waits = {name: _wait_seconds(estimate, name) for name in chain}
        if waits.get(chain[0], 0.0) > _SHORT_WAIT:
            ready = [name for name in chain if waits.get(name, 0.0) <= _SHORT_WAIT]
            if ready:
                chain = ready + [name for name in chain if name not in ready]
    # One extra try on the first model after a short wait, in case the window
    # has rolled over by then.
    attempts = chain + chain[:1]
    last_wait = ""
    pending_wait = 0.0
    for position, model in enumerate(attempts):
        if _BLOCKED.get(model, 0.0) > time.monotonic():
            # A 429 earlier in this same call showed its daily quota is gone.
            continue
        wait = pending_wait or _wait_seconds(estimate, model)
        if not pending_wait and wait > _PROBE_WAIT and not _fresh_header(model):
            # A long wait is only trusted when the provider's own header says
            # the token window really resets that soon. A long local estimate,
            # a stale snapshot or a daily-cap snapshot would stall the request
            # for nothing, so probe the API instead (a 429 costs milliseconds).
            wait = 0.0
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
                _note_headers(model, getattr(response, "headers", None))
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                retry_after = None
                if exc.headers is not None:
                    _note_headers(model, exc.headers)
                    _note_request_cap(model, exc.headers)
                    retry_after = _retry_after_seconds(exc.headers)
                if retry_after is not None:
                    last_wait = f" Try again in {int(retry_after) + 1} seconds."
                    # Respect retry-after, but never block longer than the
                    # safe maximum; the caller keeps the free-plan message.
                    if retry_after <= _MAX_WAIT:
                        if position >= len(chain) - 1:
                            pending_wait = retry_after
                        else:
                            # Another model has its own bucket; switch now.
                            pending_wait = 0.0
                    elif position >= len(attempts) - 1:
                        raise AiRewriteFailed(
                            "the free-plan rate limit was reached." + last_wait
                        ) from exc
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
        usage_data = data.get("usage") if isinstance(data, dict) else None
        used = int(usage_data.get("total_tokens", 0)) if isinstance(usage_data, dict) else 0
        prompt_tokens = int(usage_data.get("prompt_tokens", 0)) if isinstance(usage_data, dict) else 0
        completion_tokens = (
            int(usage_data.get("completion_tokens", 0)) if isinstance(usage_data, dict) else 0
        )
        if not prompt_tokens:
            prompt_tokens = _estimate_tokens(system, user)
        if not completion_tokens:
            completion_tokens = max(0, (used or estimate) - prompt_tokens)
        _record_usage(used or estimate, model)
        _record_completion_usage(
            prompt_tokens, completion_tokens, used or estimate, model
        )
        _record_model(model)
        return content
    now = time.monotonic()
    blocked = [name for name in chain if _BLOCKED.get(name, 0.0) > now]
    if blocked:
        wait = min(_BLOCKED[name] for name in blocked) - now
        raise AiRewriteFailed(
            "the free-plan daily limit was reached. "
            f"Try again in {int(wait) + 1} seconds."
        )
    raise AiRewriteFailed("the free-plan rate limit was reached." + last_wait)


def _retry_after_seconds(headers: Any) -> float | None:
    """Seconds from retry-after (or the reset header), None when unusable."""
    for name in ("retry-after", "Retry-After", "x-ratelimit-reset-tokens"):
        try:
            value = headers.get(name)
        except AttributeError:
            return None
        if value is None:
            continue
        try:
            return max(0.0, float(str(value).strip()))
        except ValueError:
            seconds = _parse_duration(str(value))
            if seconds is not None:
                return seconds
    return None
