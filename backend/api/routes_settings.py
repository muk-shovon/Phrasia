"""Local settings, including the optional Groq key (stored locally only)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends

from backend.api.deps import require_owner
from backend.api.schemas import CalibrationRequest, SettingsUpdate
from backend.config import DATA_DIR, PURPOSES, REGISTERS
from backend.db import repository

router = APIRouter(prefix="/api", tags=["settings"], dependencies=[Depends(require_owner)])

SETTINGS_PATH = DATA_DIR / "settings.json"

MODES = ("basic", "aggressive", "enhanced", "ninja")
# Legacy tone values stay valid (stored files are never broken); canonical
# register values are accepted alongside them.
TONES = ("casual", "professional", "academic", "marketing", "storytelling") + REGISTERS
MAX_ROUNDS_BY_MODE = {"basic": 1, "aggressive": 2, "enhanced": 3, "ninja": 4}

DEFAULTS: dict[str, Any] = {
    "mode": "basic",
    "tone": "casual",
    "purpose": "general",
    "variation_mode": "fixed",  # "fixed" = same result every time; "new" = new result each time
    "seed": 12345,
    # Retained so old settings files stay loadable; not shown in the UI and
    # not used as a production stopping threshold.
    "target_score": 1.0,
    "max_rounds": 1,
    "skip_extra_rounds_if_clean": True,
    "keep_unchanged_percent": 20.0,
    "locked_keywords": [],
    # Write-only: persisted locally, never returned by the settings API.
    "groq_api_key": "",
}


def _mode(value: Any) -> str:
    text = str(value or "basic").strip().lower()
    return text if text in MODES else "basic"


def _tone(value: Any) -> str:
    text = str(value or "casual").strip().lower()
    return text if text in TONES else "casual"


def _purpose(value: Any) -> str:
    text = str(value or "general").strip().lower()
    return text if text in PURPOSES else "general"


def _groq_key(value: Any) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 200 or any(ch.isspace() for ch in text):
        return ""
    return text


def _stored() -> dict[str, Any]:
    if not SETTINGS_PATH.is_file():
        return {}
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _clamp(value: Any, default: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _keywords(value: Any) -> list[str]:
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",")]
    elif isinstance(value, list):
        items = [str(part).strip() for part in value]
    else:
        items = []
    seen: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.append(item)
    return seen


def load_settings() -> dict[str, Any]:
    stored = _stored()
    mode = _mode(stored.get("mode", DEFAULTS["mode"]))
    variation_mode = "new" if str(stored.get("variation_mode", DEFAULTS["variation_mode"])).lower() in {"new", "each time", "new result each time"} else "fixed"
    default_rounds = MAX_ROUNDS_BY_MODE[mode]
    try:
        seed = int(stored.get("seed", DEFAULTS["seed"]))
    except (TypeError, ValueError):
        seed = DEFAULTS["seed"]
    settings = {
        "mode": mode,
        "tone": _tone(stored.get("tone", DEFAULTS["tone"])),
        "purpose": _purpose(stored.get("purpose", DEFAULTS["purpose"])),
        "variation_mode": variation_mode,
        "seed": max(0, seed),
        "target_score": _clamp(stored.get("target_score"), DEFAULTS["target_score"], 0, 100),
        "max_rounds": int(round(_clamp(stored.get("max_rounds", default_rounds), default_rounds, 1, 4))),
        "skip_extra_rounds_if_clean": bool(stored.get("skip_extra_rounds_if_clean", DEFAULTS["skip_extra_rounds_if_clean"])),
        "keep_unchanged_percent": _clamp(stored.get("keep_unchanged_percent"), DEFAULTS["keep_unchanged_percent"], 0, 100),
        "locked_keywords": _keywords(stored.get("locked_keywords", DEFAULTS["locked_keywords"])),
        "groq_key_set": bool(_groq_key(stored.get("groq_api_key", ""))),
    }
    # Old provider/hosted settings and removed keys are ignored, never errors.
    return settings


def save_settings(patch: dict[str, Any]) -> dict[str, Any]:
    stored = _stored()
    known = set(DEFAULTS)
    for key, value in patch.items():
        if key in known:
            stored[key] = _groq_key(value) if key == "groq_api_key" else value
    # Scrub removed provider/hosted keys from disk if present.
    stored = {key: value for key, value in stored.items() if key in known}
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(stored, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(SETTINGS_PATH, 0o600)
    except OSError:
        pass
    return load_settings()


@router.get("/settings")
def read_settings() -> dict[str, Any]:
    settings = load_settings()
    return {
        **settings,
        "modes": list(MODES),
        "tones": list(TONES),
        "purposes": list(PURPOSES),
        "config_path": str(SETTINGS_PATH),
    }


@router.put("/settings")
def write_settings(payload: SettingsUpdate) -> dict[str, Any]:
    patch = payload.model_dump(exclude_none=True)
    return save_settings(patch)


@router.get("/settings/ai-status")
def ai_status() -> dict[str, Any]:
    """Live Groq reachability for the green/red status dot (never returns the key)."""
    from backend.core import groq as groq_client

    return {"groq": groq_client.check_working()}


@router.post("/settings/cache/clear")
def clear_cache() -> dict[str, Any]:
    return {"deleted": repository.cache_clear()}


@router.post("/settings/clear-history")
def clear_history() -> dict[str, Any]:
    return {"deleted": repository.clear_history()}


@router.post("/settings/calibration", status_code=201)
def record_calibration(payload: CalibrationRequest) -> dict[str, int | bool]:
    from backend.engine import calibration

    row_id = calibration.record(
        detector_name=payload.detector_name,
        external_percent=payload.external_percent,
        flagged_sentences=payload.flagged_sentences,
        proxy_score=payload.proxy_score,
        feature_snapshot=payload.feature_snapshot,
    )
    return {"id": row_id, "saved": True}


@router.get("/settings/calibration")
def list_calibration() -> dict[str, list]:
    return {"calibration": repository.list_calibration()}


@router.post("/settings/calibration/update")
def update_calibration() -> dict[str, object]:
    from backend.engine import calibration

    return calibration.calibrate()
