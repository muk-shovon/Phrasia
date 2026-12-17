"""Config loading, hashing and run metadata for the eval harness."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]

DEFAULTS: dict[str, Any] = {
    "dataset": "eval/data/prompts.v1.jsonl",
    "run": {
        "label": "",
        "seed": 12345,
        "split": "all",
        "subset": None,
        "smoke_ids": [],
        "ids": [],
        "limit": None,
        "tone": "neutral",
        "strength": "standard",
        "purpose": "general",
        "variation": 0,
        "level": None,
        "allow_unshipped_level": False,
        "progress_every": 10,
    },
    "provider": {
        "mode": "local",
    },
    "rewrite": {
        "candidates": 1,
        "max_provider_calls": None,
        "rerank": None,
    },
    "metrics": {
        "proxy_pass_threshold": 40.0,
        "external_detectors": [],
        "semantic": {
            "embedding_url": None,
            "nli_url": None,
            "timeout_seconds": 20,
            "lexical_similarity": True,
        },
        "bootstrap": {
            "iterations": 1000,
            "confidence": 0.95,
        },
        "style_signal": {
            "enabled": True,
            "threshold": 0.5,
            "bootstrap_iterations": 500,
        },
    },
    "pricing": {
        "input_usd_per_million": 0.0,
        "output_usd_per_million": 0.0,
    },
    "gate": {
        # Absolute limits (used by the CI smoke subset).
        "max_hard_violation_rate": 0.05,
        "max_soft_violation_rate": 0.60,
        "min_fact_recall": 0.85,
        "max_error_rate": 0.0,
        # Allowed movement against a reference run.
        "max_hard_violation_increase": 0.0,
        "min_fact_recall_delta": -0.02,
        "max_soft_violation_increase": 0.05,
        "max_error_increase": 0.05,
        "max_grammar_error_delta_increase": 0.05,
    },
}


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: str | Path) -> dict[str, Any]:
    """Load YAML (or JSON) and deep-merge it over the defaults."""
    file = Path(path)
    if not file.is_file():
        raise FileNotFoundError(f"Config not found: {file}")
    raw = yaml.safe_load(file.read_text(encoding="utf-8"))
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError(f"Config must be a mapping, got {type(raw).__name__}")
    config = _merge(DEFAULTS, raw)
    _validate(config)
    return config


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate(config: dict[str, Any]) -> None:
    """Schema-validate the merged eval config (fail fast on bad YAML)."""
    mode = str(config.get("provider", {}).get("mode", "local")).lower()
    if mode not in {"local", "groq", "auto"}:
        raise ValueError("provider.mode must be local, groq or auto")
    dataset = Path(str(config["dataset"]))
    if not dataset.is_absolute():
        dataset = ROOT / dataset
    if not dataset.is_file():
        raise FileNotFoundError(f"Dataset not found: {dataset}")
    run = config.get("run") or {}
    split = str(run.get("split", "all"))
    if split not in {"all", "dev", "heldout"}:
        raise ValueError("run.split must be all, dev or heldout")
    level = run.get("level")
    if level is not None and (not _is_int(level) or not 1 <= int(level) <= 10):
        raise ValueError("run.level must be null or an integer between 1 and 10")
    if not isinstance(run.get("allow_unshipped_level", False), bool):
        raise ValueError("run.allow_unshipped_level must be a boolean")
    if not _is_int(run.get("seed", 0)):
        raise ValueError("run.seed must be an integer")
    if not _is_int(run.get("variation", 0)) or int(run.get("variation", 0)) < 0:
        raise ValueError("run.variation must be a non-negative integer")
    limit = run.get("limit")
    if limit is not None and (not _is_int(limit) or int(limit) <= 0):
        raise ValueError("run.limit must be null or a positive integer")

    rewrite = config.get("rewrite") or {}
    candidates = rewrite.get("candidates", 1)
    if not _is_int(candidates) or not 1 <= int(candidates) <= 5:
        raise ValueError("rewrite.candidates must be an integer between 1 and 5")
    max_calls = rewrite.get("max_provider_calls")
    if max_calls is not None and (not _is_int(max_calls) or int(max_calls) <= 0):
        raise ValueError("rewrite.max_provider_calls must be null or a positive integer")
    rerank_weights = rewrite.get("rerank")
    if rerank_weights is not None:
        known = {"human_probability", "meaning", "fluency",
                 "style_drift", "burstiness", "soft_penalty"}
        if not isinstance(rerank_weights, dict):
            raise ValueError("rewrite.rerank must be a mapping of component weights")
        unknown = set(rerank_weights) - known
        if unknown:
            raise ValueError(f"Unknown rerank weights: {sorted(unknown)}")
        for key, value in rerank_weights.items():
            if not _is_number(value) or not 0.0 <= float(value) <= 1.0:
                raise ValueError(f"rewrite.rerank.{key} must be a number between 0 and 1")
        if rerank_weights and sum(float(v) for v in rerank_weights.values()) <= 0:
            raise ValueError("rewrite.rerank weights must have a positive total")

    metrics = config.get("metrics") or {}
    threshold = metrics.get("proxy_pass_threshold", 40.0)
    if not _is_number(threshold) or not 0.0 <= float(threshold) <= 100.0:
        raise ValueError("metrics.proxy_pass_threshold must be between 0 and 100")
    if not isinstance(metrics.get("external_detectors", []), list):
        raise ValueError("metrics.external_detectors must be a list")
    semantic = metrics.get("semantic") or {}
    if not isinstance(semantic, dict):
        raise ValueError("metrics.semantic must be a mapping")
    timeout = semantic.get("timeout_seconds", 20)
    if not _is_number(timeout) or float(timeout) <= 0:
        raise ValueError("metrics.semantic.timeout_seconds must be positive")
    for url_key in ("embedding_url", "nli_url"):
        url = semantic.get(url_key)
        if url is not None and not isinstance(url, str):
            raise ValueError(f"metrics.semantic.{url_key} must be a string or null")
    bootstrap = metrics.get("bootstrap") or {}
    try:
        confidence = float(bootstrap.get("confidence", 0.95))
    except (TypeError, ValueError) as exc:
        raise ValueError("metrics.bootstrap.confidence must be a number") from exc
    if not 0.5 < confidence < 1.0:
        raise ValueError("metrics.bootstrap.confidence must be between 0.5 and 1.0")
    iterations = bootstrap.get("iterations", 1000)
    if not _is_int(iterations) or int(iterations) < 0:
        raise ValueError("metrics.bootstrap.iterations must be a non-negative integer")
    style = metrics.get("style_signal") or {}
    style_threshold = style.get("threshold", 0.5)
    if not _is_number(style_threshold) or not 0.0 <= float(style_threshold) <= 1.0:
        raise ValueError("metrics.style_signal.threshold must be between 0 and 1")

    pricing = config.get("pricing") or {}
    for key in ("input_usd_per_million", "output_usd_per_million"):
        rate = pricing.get(key, 0.0)
        if not _is_number(rate) or float(rate) < 0:
            raise ValueError(f"pricing.{key} must be a non-negative number")

    gate = config.get("gate") or {}
    for key, value in gate.items():
        if not _is_number(value):
            raise ValueError(f"gate.{key} must be a number")
        if key.startswith("max_") and key.endswith("_rate"):
            if not 0.0 <= float(value) <= 1.0:
                raise ValueError(f"gate.{key} must be between 0 and 1")
        elif key == "min_fact_recall":
            if not 0.0 <= float(value) <= 1.0:
                raise ValueError("gate.min_fact_recall must be between 0 and 1")
        elif key.endswith("_delta") or key.endswith("_increase"):
            if not -1.0 <= float(value) <= 5.0:
                raise ValueError(f"gate.{key} must be between -1 and 5")


def resolve_path(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def canonical(config: dict[str, Any]) -> str:
    return json.dumps(config, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def config_hash(config: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(config).encode("utf-8")).hexdigest()


def file_hash(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git_sha() -> str:
    """Best-effort current commit, without requiring git on PATH."""
    override = os.environ.get("PHRASIA_GIT_SHA", "").strip()
    if override:
        return override
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        sha = result.stdout.strip()
        if result.returncode == 0 and sha:
            return sha
    except (OSError, subprocess.SubprocessError):
        pass
    git_dir = ROOT / ".git"
    try:
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: "):
            ref = head[5:].strip()
            ref_path = git_dir / ref
            if ref_path.is_file():
                return ref_path.read_text(encoding="utf-8").strip()
        if len(head) == 40:
            return head
    except OSError:
        pass
    return "unknown"


def timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def run_metadata(config: dict[str, Any], dataset_path: str | Path) -> dict[str, Any]:
    return {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "timestamp": timestamp(),
        "label": str(config.get("run", {}).get("label") or ""),
        "config_sha256": config_hash(config),
        "config": config,
        "dataset": str(dataset_path),
        "dataset_sha256": file_hash(dataset_path),
        "git_sha": git_sha(),
        "seed": int(config["run"]["seed"]),
        "provider_mode": str(config["provider"]["mode"]),
    }
