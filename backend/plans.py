"""Subscription plans: limits from configs/plans.yaml plus env overrides."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

PLANS_PATH = Path(__file__).resolve().parent.parent / "configs" / "plans.yaml"


def _validate_plans(data: Any) -> dict[str, Any]:
    """Schema-validate the plans mapping (fail fast on bad configuration)."""
    from backend.config import MAX_WORDS_PER_REQUEST

    plans = data.get("plans") if isinstance(data, dict) else None
    if not isinstance(plans, dict) or not plans:
        raise ValueError("configs/plans.yaml needs a non-empty plans mapping")
    if str(data.get("version")) != "1":
        raise ValueError("configs/plans.yaml must carry version: 1")
    if "free" not in plans:
        raise ValueError("configs/plans.yaml must define a 'free' plan")
    for name, spec in plans.items():
        if not isinstance(spec, dict):
            raise ValueError(f"Plan {name!r} must be a mapping")
        if not str(spec.get("label") or "").strip():
            raise ValueError(f"Plan {name!r} needs a label")
        for field_name in ("daily_words", "monthly_words", "max_words_per_request"):
            value = spec.get(field_name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"Plan {name!r} field {field_name} must be an integer")
            if value < 0:
                raise ValueError(f"Plan {name!r} field {field_name} must be >= 0")
        if int(spec["max_words_per_request"]) > MAX_WORDS_PER_REQUEST:
            raise ValueError(
                f"Plan {name!r} max_words_per_request exceeds the product cap "
                f"({MAX_WORDS_PER_REQUEST})"
            )
        daily, monthly = int(spec["daily_words"]), int(spec["monthly_words"])
        if daily and monthly and monthly < daily:
            raise ValueError(f"Plan {name!r} monthly_words must be >= daily_words")
    return plans


def load_plans(path: str | Path | None = None) -> dict[str, Any]:
    file = Path(path) if path is not None else PLANS_PATH
    return _validate_plans(yaml.safe_load(file.read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def _raw() -> dict[str, Any]:
    return load_plans(PLANS_PATH)


def _env_int(name: str, fallback: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return fallback
    try:
        return max(0, int(raw))
    except ValueError:
        return fallback


def get(name: str | None) -> dict[str, Any]:
    key = str(name or "free").strip().lower()
    plans = _raw()
    spec = dict(plans.get(key) or plans.get("free") or {})
    label = str(spec.get("label") or key.title())
    upper = key.upper()
    return {
        "name": key,
        "label": label,
        "daily_words": _env_int(
            f"PHRASIA_PLAN_{upper}_DAILY_WORDS", int(spec.get("daily_words") or 0)
        ),
        "monthly_words": _env_int(
            f"PHRASIA_PLAN_{upper}_MONTHLY_WORDS", int(spec.get("monthly_words") or 0)
        ),
        "max_words_per_request": int(spec.get("max_words_per_request") or 5000),
        # Price ids live in the environment, never in the repo.
        "stripe_price_id": os.environ.get(f"STRIPE_PRICE_{upper}", "").strip(),
    }


def all_plans() -> list[dict[str, Any]]:
    return [get(name) for name in sorted(_raw())]


def quota_exceeded_message(plan: dict[str, Any], reset_iso: str) -> str:
    return (
        f"You have reached your {plan['label']} plan word quota. "
        f"Usage resets at {reset_iso} UTC, or upgrade your plan to continue."
    )
