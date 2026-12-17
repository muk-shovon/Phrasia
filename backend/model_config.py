"""Provider model configuration from configs/models.yaml.

The model chain is configuration, not code: ``configs/models.yaml`` is
schema-validated on load (version, model-id shape, unique non-empty chain,
alternate model present in the chain). Environment overrides keep the old
behaviour available: ``GROQ_MODEL`` pins one model and
``PHRASIA_GROQ_MODELS`` replaces the chain outright.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

MODELS_PATH = Path(__file__).resolve().parent.parent / "configs" / "models.yaml"
_MODEL_ID = re.compile(r"^[A-Za-z0-9][\w:./-]{0,119}$")


@dataclass(frozen=True)
class ModelConfig:
    version: int
    default_model: str
    fallback_models: tuple[str, ...]
    alternate_model: str

    @property
    def chain(self) -> list[str]:
        return [self.default_model, *self.fallback_models]


def _valid_model(value: Any) -> str:
    text = str(value or "").strip()
    if not _MODEL_ID.match(text):
        raise ValueError(f"Invalid model id in configs/models.yaml: {value!r}")
    return text


def load_model_config(path: str | Path | None = None) -> ModelConfig:
    """Load and schema-validate the model configuration file."""
    file = Path(path) if path is not None else MODELS_PATH
    raw = yaml.safe_load(file.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("configs/models.yaml must be a mapping")
    version = raw.get("version")
    if version != 1:
        raise ValueError(f"Unsupported models config version: {version!r}")
    provider = str(raw.get("provider") or "groq").strip().lower()
    if provider != "groq":
        raise ValueError(f"Unsupported models provider: {provider!r}")
    default_model = _valid_model(raw.get("default_model"))
    fallbacks_raw = raw.get("fallback_models") or []
    if not isinstance(fallbacks_raw, list):
        raise ValueError("fallback_models must be a list")
    fallbacks = tuple(_valid_model(item) for item in fallbacks_raw)
    if len(set(fallbacks)) != len(fallbacks):
        raise ValueError("fallback_models contains duplicates")
    if default_model in fallbacks:
        raise ValueError("default_model must not repeat in fallback_models")
    alternate = raw.get("alternate_model")
    if alternate:
        alternate_text = _valid_model(alternate)
        if alternate_text != default_model and alternate_text not in fallbacks:
            raise ValueError("alternate_model must be in the configured chain")
    else:
        alternate_text = fallbacks[0] if fallbacks else default_model
    return ModelConfig(1, default_model, fallbacks, alternate_text)


@lru_cache(maxsize=1)
def model_config() -> ModelConfig:
    return load_model_config(MODELS_PATH)


def _env_chain() -> list[str] | None:
    raw = os.environ.get("PHRASIA_GROQ_MODELS", "").strip()
    if not raw:
        return None
    chain: list[str] = []
    for item in raw.split(","):
        text = item.strip()
        if not text:
            continue
        if not _MODEL_ID.match(text):
            raise ValueError(f"Invalid model id in PHRASIA_GROQ_MODELS: {text!r}")
        if text not in chain:
            chain.append(text)
    return chain or None


def model_chain() -> list[str]:
    """Models to try in order (env overrides win over the YAML chain)."""
    override = _env_chain()
    if override:
        return override
    pinned = os.environ.get("GROQ_MODEL", "").strip()
    if pinned and _MODEL_ID.match(pinned):
        return [pinned]
    return model_config().chain


def model_name() -> str:
    pinned = os.environ.get("GROQ_MODEL", "").strip()
    if pinned and _MODEL_ID.match(pinned):
        return pinned
    return model_chain()[0]


def alternate_model() -> str:
    pinned = os.environ.get("GROQ_MODEL", "").strip()
    if pinned and _MODEL_ID.match(pinned):
        return pinned
    chain = model_chain()
    configured = model_config().alternate_model
    if configured in chain and configured != chain[0]:
        return configured
    return chain[1] if len(chain) > 1 else chain[0]
