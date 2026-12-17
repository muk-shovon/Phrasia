"""Run the real Phrasia rewrite path for one evaluation row.

No provider is mocked here. ``local`` explicitly disables Groq and exercises
the deterministic engine. ``groq`` refuses to run unless a key is configured.
``auto`` uses whatever the server would use and records the actual mode.
"""

from __future__ import annotations

import os
import time
from contextlib import contextmanager
from typing import Any, Iterator

from backend.core import groq, humanizer
from backend.engine import ml as ml_model


def availability() -> dict[str, Any]:
    """What the real provider would do right now, without calling it."""
    configured = groq.configured()
    ml_info = ml_model.info()
    return {
        "groq_configured": configured,
        "groq_models": list(groq.model_chain()) if configured else [],
        "groq_disabled": os.environ.get("PHRASIA_GROQ", "").strip().lower()
        in {"off", "0", "no"},
        "ml_available": bool(ml_info.get("working")),
        "ml_model": str(ml_info.get("model") or ""),
        "ml": ml_info,
    }


@contextmanager
def provider_environment(mode: str) -> Iterator[None]:
    previous = os.environ.get("PHRASIA_GROQ")
    try:
        if mode in {"local", "ml", "rule"}:
            os.environ["PHRASIA_GROQ"] = "off"
        elif mode in {"groq", "api"}:
            os.environ.pop("PHRASIA_GROQ", None)
            if not groq.configured():
                raise RuntimeError(
                    "provider.mode=groq requires GROQ_API_KEY (or a saved key). "
                    "The benchmark never mocks the provider."
                )
        yield
    finally:
        if previous is None:
            os.environ.pop("PHRASIA_GROQ", None)
        else:
            os.environ["PHRASIA_GROQ"] = previous


def run_one(row: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    run = config["run"]
    mode = str(config["provider"]["mode"]).lower()
    with provider_environment(mode):
        provider_active = groq.configured()
        if provider_active:
            groq.reset_usage()
            groq.reset_call_models()
        started = time.perf_counter()
        rewrite = config.get("rewrite") or {}
        weights = rewrite.get("rerank") or None
        engine_mode = {
            "local": "rule",
            "rule": "rule",
            "groq": "api",
            "api": "api",
            "ml": "ml",
            "offline": "ml",
            "auto": "auto",
        }.get(mode, "auto")
        result = humanizer.humanize(
            str(row["text"]),
            tone=str(run.get("tone", "neutral")),
            strength=str(run.get("strength", "standard")),
            variation=int(run.get("variation", 0)),
            clean_invisible=True,
            replace_dashes=True,
            straight_quotes=True,
            purpose=str(run.get("purpose", "general")),
            n_candidates=int(rewrite.get("candidates", 1) or 1),
            rerank_weights=weights if isinstance(weights, dict) and weights else None,
            max_provider_calls=(
                int(rewrite["max_provider_calls"])
                if rewrite.get("max_provider_calls") is not None
                else None
            ),
            level=(
                int(run["level"]) if run.get("level") is not None else None
            ),
            allow_unshipped_level=bool(run.get("allow_unshipped_level", False)),
            engine_mode=engine_mode,
        )
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        usage = groq.usage() if provider_active else {
            "calls": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "models": [],
        }
    meta = result.get("meta", {})
    # Only the stats the humanizer recorded for this document count. Falling
    # back to module-level state would leak a previous document's numbers.
    stats = meta.get("ai_stats") or {}
    return {
        "result": result,
        "latency_ms": elapsed_ms,
        "meta": meta,
        "usage": usage,
        "ai_stats": stats,
        "provider": {
            "requested_mode": mode,
            "actual_mode": meta.get("ai_mode", "rule"),
            "models": (
                meta.get("groq_models")
                or ([meta["engine_model"]] if meta.get("engine_model") else [])
            ),
        },
    }
