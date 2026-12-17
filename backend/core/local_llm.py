"""Offline local ML provider via an OpenAI-compatible HTTP endpoint.

Supports Ollama, LM Studio, llama.cpp server and similar local runtimes
that expose ``/v1/chat/completions``. Everything stays on the user's
machine or local network; no cloud key is needed. The model itself is
installed by the user (for example ``ollama pull qwen2.5:3b``), not
bundled here.

The module mirrors the small client surface ``backend.core.groq`` exposes
so the shared AI rewrite pipeline, validators and fact gate can be reused
unchanged.
"""
from __future__ import annotations

import ipaddress
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

from backend.core.ai import AiRewriteFailed

DEFAULT_URL = "http://127.0.0.1:11434/v1"
DEFAULT_MODEL = "qwen2.5:3b"
_USER_AGENT = "Phrasia/0.2.0"
_urlopen = urllib.request.urlopen

_LOCK = threading.Lock()
_LOCAL = threading.local()

_CONFIG: ContextVar[dict[str, Any] | None] = ContextVar("phrasia_local_ml", default=None)


def validate_url(value: Any) -> str:
    """Return a safe local endpoint URL, or DEFAULT_URL for rejected input.

    Hosted deployments must not be usable as an SSRF proxy to arbitrary
    internet hosts. Loopback, private ranges and local-style hostnames are
    accepted; anything else falls back to the loopback default. Operators
    who really need a different host can set
    ``PHRASIA_OFFLINE_ML_ALLOW_ANY_HOST=1``.
    """
    text = str(value or "").strip()
    if not text:
        return DEFAULT_URL
    try:
        parsed = urllib.parse.urlsplit(text)
    except ValueError:
        return DEFAULT_URL
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password:
        return DEFAULT_URL
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return DEFAULT_URL
    if os.environ.get("PHRASIA_OFFLINE_ML_ALLOW_ANY_HOST", "").strip().lower() in {"1", "true", "yes"}:
        return text.rstrip("/")
    allowed = host in {"localhost", "host.docker.internal"} or host.endswith(".local") or host.endswith(".localhost")
    if not allowed:
        try:
            address = ipaddress.ip_address(host)
            allowed = address.is_loopback or address.is_private or address.is_link_local
        except ValueError:
            allowed = False
    if not allowed:
        return DEFAULT_URL
    return text.rstrip("/")


def _settings_file() -> dict[str, Any]:
    try:
        from backend.config import DATA_DIR

        data = json.loads((DATA_DIR / "settings.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _current() -> dict[str, Any]:
    override = _CONFIG.get()
    if override is not None:
        return override
    stored = _settings_file()
    enabled_env = os.environ.get("PHRASIA_OFFLINE_ML", "").strip().lower()
    enabled = stored.get("offline_ml_enabled")
    if enabled_env:
        enabled = enabled_env not in {"off", "0", "no", "false"}
    return {
        "enabled": bool(enabled),
        "url": validate_url(
            os.environ.get("PHRASIA_OFFLINE_ML_URL", "").strip()
            or stored.get("offline_ml_url")
            or DEFAULT_URL
        ),
        "model": str(
            os.environ.get("PHRASIA_OFFLINE_ML_MODEL", "").strip()
            or stored.get("offline_ml_model")
            or DEFAULT_MODEL
        ).strip()[:120] or DEFAULT_MODEL,
    }


@contextmanager
def using_config(url: str | None, model: str | None, enabled: bool | None = None) -> Iterator[None]:
    """Per-user/hosted settings override (never stores secrets)."""
    token = _CONFIG.set({
        "enabled": bool(enabled),
        "url": validate_url(url),
        "model": str(model or DEFAULT_MODEL).strip()[:120] or DEFAULT_MODEL,
    })
    try:
        yield
    finally:
        _CONFIG.reset(token)


def configured() -> bool:
    cfg = _current()
    return bool(cfg["enabled"] and cfg["url"] and cfg["model"])


def base_url() -> str:
    return str(_current()["url"]).rstrip("/")


def model_name() -> str:
    return str(_current()["model"])


def model_chain() -> list[str]:
    return [model_name()] if configured() else []


def alternate_model() -> str:
    return model_name()


def _empty_usage() -> dict[str, Any]:
    return {
        "calls": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "models": [],
    }


def reset_usage() -> None:
    _LOCAL.usage = _empty_usage()


def usage() -> dict[str, Any]:
    current = getattr(_LOCAL, "usage", None) or _empty_usage()
    return {
        "calls": int(current.get("calls", 0)),
        "prompt_tokens": int(current.get("prompt_tokens", 0)),
        "completion_tokens": int(current.get("completion_tokens", 0)),
        "total_tokens": int(current.get("total_tokens", 0)),
        "models": list(current.get("models", [])),
    }


def reset_call_models() -> None:
    _LOCAL.models = []
    _LOCAL.model = ""


def last_models() -> list[str]:
    models = getattr(_LOCAL, "models", None)
    if models:
        return list(models)
    return [model_name()] if configured() else []


def last_model() -> str:
    return str(getattr(_LOCAL, "model", "") or (model_name() if configured() else ""))


def _record(model: str, prompt_tokens: int, completion_tokens: int, total_tokens: int) -> None:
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
    _LOCAL.model = model
    call_models = getattr(_LOCAL, "models", None)
    if call_models is None:
        call_models = _LOCAL.models = []
    if model not in call_models:
        call_models.append(model)


def _strip_thinking(content: str) -> str:
    open_tag = "<" + "think" + ">"
    close_tag = "</" + "think" + ">"
    while open_tag in content and close_tag in content:
        start = content.find(open_tag)
        end = content.find(close_tag, start)
        if end == -1:
            break
        content = content[:start] + content[end + len(close_tag):]
    if close_tag in content:
        content = content.rsplit(close_tag, 1)[1]
    return content.replace(open_tag, "").strip()


def check_working(*, timeout: float = 1.5) -> dict[str, Any]:
    """Lightweight reachability probe for Settings UI (never sends text)."""
    if not configured():
        return {
            "configured": False,
            "working": False,
            "state": "not_configured",
            "model": model_name(),
            "url": base_url(),
            "detail": "Offline ML is not enabled or has no endpoint/model.",
        }
    request = urllib.request.Request(
        f"{base_url()}/models",
        headers={"Accept": "application/json", "User-Agent": _USER_AGENT},
        method="GET",
    )
    try:
        with _urlopen(request, timeout=timeout) as response:
            response.read()
        return {
            "configured": True,
            "working": True,
            "state": "working",
            "model": model_name(),
            "url": base_url(),
            "detail": "Offline ML endpoint is reachable.",
        }
    except Exception:
        return {
            "configured": True,
            "working": False,
            "state": "not_working",
            "model": model_name(),
            "url": base_url(),
            "detail": "Offline ML endpoint is not reachable. Start Ollama/LM Studio or check the URL.",
        }


def chat(system: str, user: str, *, timeout: float = 180.0, model: str | None = None) -> str:
    """One local chat completion. Raises AiRewriteFailed on transport errors."""
    if not configured():
        raise AiRewriteFailed("offline ML is not enabled or configured")
    name = model or model_name()
    payload: dict[str, Any] = {
        "model": name,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.7,
        "stream": False,
    }
    request = urllib.request.Request(
        f"{base_url()}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": _USER_AGENT,
        },
        method="POST",
    )
    started = time.perf_counter()
    try:
        with _urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise AiRewriteFailed(
                f"offline ML model '{name}' was not found or the endpoint URL is wrong"
            ) from exc
        raise AiRewriteFailed(f"offline ML endpoint returned HTTP {exc.code}") from exc
    except Exception:
        raise AiRewriteFailed(
            "offline ML endpoint was not reachable (is Ollama or another local server running?)"
        ) from None
    try:
        data = json.loads(raw.decode("utf-8"))
        content = _strip_thinking(str(data["choices"][0]["message"]["content"]))
    except Exception:
        raise AiRewriteFailed("offline ML endpoint returned an unexpected response") from None
    if not content:
        raise AiRewriteFailed("offline ML endpoint returned an empty response")
    usage_data = data.get("usage") if isinstance(data, dict) else None
    prompt_tokens = int(usage_data.get("prompt_tokens", 0)) if isinstance(usage_data, dict) else 0
    completion_tokens = int(usage_data.get("completion_tokens", 0)) if isinstance(usage_data, dict) else 0
    total_tokens = int(usage_data.get("total_tokens", 0)) if isinstance(usage_data, dict) else 0
    if not prompt_tokens:
        prompt_tokens = max(1, (len(system) + len(user)) // 4)
    if not completion_tokens:
        completion_tokens = max(1, len(content) // 4)
    if not total_tokens:
        total_tokens = prompt_tokens + completion_tokens
    _record(name, prompt_tokens, completion_tokens, total_tokens)
    _ = started
    return content
