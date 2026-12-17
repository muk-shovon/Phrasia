"""Local settings, including the optional Groq key (stored locally only)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends

from backend.api.deps import get_current_user, require_owner
from backend.api.schemas import CalibrationRequest, SettingsUpdate
from backend.auth import UserContext
from backend.config import DATA_DIR, PURPOSES, REGISTERS
from backend.core import local_llm
from backend.db import repository

router = APIRouter(prefix="/api", tags=["settings"], dependencies=[Depends(require_owner)])

SETTINGS_PATH = DATA_DIR / "settings.json"

MODES = ("basic", "aggressive", "enhanced", "ninja")
# Engine selector: auto = Groq API when a key is set, else offline ML when
# enabled, else the built-in rule engine. api/offline/rule force one path.
ENGINE_MODES = ("auto", "api", "offline", "rule")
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
    "engine_mode": "auto",
    "offline_ml_enabled": False,
    "offline_ml_url": local_llm.DEFAULT_URL,
    "offline_ml_model": local_llm.DEFAULT_MODEL,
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


def _engine_mode(value: Any) -> str:
    text = str(value or "auto").strip().lower()
    return text if text in ENGINE_MODES else "auto"


def _offline_model(value: Any) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 120 or any(ch.isspace() for ch in text):
        return local_llm.DEFAULT_MODEL
    return text


def _sanitized(key: str, value: Any) -> Any:
    if key == "engine_mode":
        return _engine_mode(value)
    if key == "offline_ml_enabled":
        return bool(value)
    if key == "offline_ml_url":
        return local_llm.validate_url(value)
    if key == "offline_ml_model":
        return _offline_model(value)
    return value


def _stored_file() -> dict[str, Any]:
    if not SETTINGS_PATH.is_file():
        return {}
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _is_db_user(user_id: str | None) -> bool:
    """Hosted password/OIDC users keep per-user settings in the database;
    the local and legacy-token operator profiles use the settings file."""
    if not user_id:
        return False
    row = repository.get_user(user_id)
    return row is not None and str(row.get("auth_provider") or "") in {"password", "oidc"}


def _stored(user_id: str | None = None) -> dict[str, Any]:
    if user_id and _is_db_user(user_id):
        return repository.get_user_settings(user_id)
    return _stored_file()


def _raw_groq_key(stored: dict[str, Any], user_id: str | None) -> str:
    raw = str(stored.get("groq_api_key") or "")
    if user_id and _is_db_user(user_id) and raw.startswith("enc1:"):
        from backend import auth as auth_module

        return auth_module.decrypt_secret(raw)
    return raw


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


def load_settings(user_id: str | None = None) -> dict[str, Any]:
    stored = _stored(user_id)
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
        "groq_key_set": bool(_groq_key(_raw_groq_key(stored, user_id))),
        "engine_mode": _engine_mode(stored.get("engine_mode", DEFAULTS["engine_mode"])),
        "offline_ml_enabled": bool(stored.get("offline_ml_enabled", DEFAULTS["offline_ml_enabled"])),
        "offline_ml_url": local_llm.validate_url(
            stored.get("offline_ml_url", DEFAULTS["offline_ml_url"])
        ),
        "offline_ml_model": _offline_model(
            stored.get("offline_ml_model", DEFAULTS["offline_ml_model"])
        ),
    }
    # Old provider/hosted settings and removed keys are ignored, never errors.
    return settings


def user_groq_key(user_id: str | None) -> str:
    """The decrypted per-user Groq key for hosted users ('' for file users)."""
    if not user_id or not _is_db_user(user_id):
        return ""
    return _groq_key(_raw_groq_key(repository.get_user_settings(user_id), user_id))


def save_settings(patch: dict[str, Any], user_id: str | None = None) -> dict[str, Any]:
    known = set(DEFAULTS)
    if user_id and _is_db_user(user_id):
        from backend import auth as auth_module

        stored = repository.get_user_settings(user_id)
        for key, value in patch.items():
            if key not in known:
                continue
            if key == "groq_api_key":
                clean = _groq_key(value)
                stored[key] = auth_module.encrypt_secret(clean) if clean else ""
            else:
                stored[key] = _sanitized(key, value)
        stored = {key: value for key, value in stored.items() if key in known}
        repository.set_user_settings(user_id, stored)
        return load_settings(user_id)
    stored = _stored_file()
    for key, value in patch.items():
        if key in known:
            stored[key] = _groq_key(value) if key == "groq_api_key" else _sanitized(key, value)
    # Scrub removed provider/hosted keys from disk if present.
    stored = {key: value for key, value in stored.items() if key in known}
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(stored, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(SETTINGS_PATH, 0o600)
    except OSError:
        pass
    return load_settings(user_id)


@router.get("/settings")
def read_settings(user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    settings = load_settings(user.id)
    return {
        **settings,
        "modes": list(MODES),
        "tones": list(TONES),
        "purposes": list(PURPOSES),
        "config_path": "database" if _is_db_user(user.id) else str(SETTINGS_PATH),
    }


@router.put("/settings")
def write_settings(payload: SettingsUpdate,
                   user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    patch = payload.model_dump(exclude_none=True)
    return save_settings(patch, user.id)


@router.get("/settings/ai-status")
def ai_status(user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    """Live Groq / offline ML reachability for status dots (never returns keys)."""
    from backend.core import groq as groq_client

    settings = load_settings(user.id)
    with groq_client.using_api_key(user_groq_key(user.id) or None), local_llm.using_config(
        settings.get("offline_ml_url"),
        settings.get("offline_ml_model"),
        bool(settings.get("offline_ml_enabled")),
    ):
        return {
            "groq": groq_client.check_working(),
            "offline_ml": local_llm.check_working(),
            "engine_mode": settings.get("engine_mode"),
        }


@router.post("/settings/cache/clear")
def clear_cache(user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    return {"deleted": repository.cache_clear()}


@router.post("/settings/clear-history")
def clear_history(user: UserContext = Depends(get_current_user)) -> dict[str, Any]:
    return {"deleted": repository.clear_history(user.id)}


@router.post("/settings/calibration", status_code=201)
def record_calibration(payload: CalibrationRequest,
                       user: UserContext = Depends(get_current_user)) -> dict[str, int | bool]:
    from backend.engine import calibration

    row_id = calibration.record(
        detector_name=payload.detector_name,
        external_percent=payload.external_percent,
        flagged_sentences=payload.flagged_sentences,
        proxy_score=payload.proxy_score,
        feature_snapshot=payload.feature_snapshot,
        owner_id=user.id,
    )
    return {"id": row_id, "saved": True}


@router.get("/settings/calibration")
def list_calibration(user: UserContext = Depends(get_current_user)) -> dict[str, list]:
    return {"calibration": repository.list_calibration(owner_id=user.id)}


@router.post("/settings/calibration/update")
def update_calibration(user: UserContext = Depends(get_current_user)) -> dict[str, object]:
    from backend.engine import calibration

    return calibration.calibrate(owner_id=user.id)
