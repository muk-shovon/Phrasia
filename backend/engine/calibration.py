"""Calibration log for manual checks in real third-party detectors.

Stored in local SQLite only. No network. A local `calibrate` command applies a
simple online update to ensemble weights; nothing is sent anywhere.
"""
from __future__ import annotations

import json
from typing import Any

from backend.db import repository
from backend.engine import proxy

FEATURES = (
    "macro", "sentence", "micro", "sentence_length_cv", "vocabulary_diversity",
    "average_word_commonness", "connector_density", "triad_count",
    "ai_lexicon_density", "repeated_bigrams", "hedge_density",
    "quantifier_density", "start_diversity",
)


def record(
    *,
    detector_name: str,
    external_percent: float,
    flagged_sentences: list[str],
    proxy_score: float,
    feature_snapshot: dict[str, Any] | None = None,
) -> int:
    return repository.add_calibration(
        detector_name=detector_name,
        external_percent=external_percent,
        flagged_sentences=flagged_sentences,
        proxy_score=proxy_score,
        feature_snapshot=feature_snapshot or {},
    )


def calibrate(limit: int = 500) -> dict[str, Any]:
    """Simple local update: compare proxy vs external, nudge weights."""
    rows = repository.list_calibration(limit=limit)
    if len(rows) < 2:
        return {"updated": False, "reason": "need at least 2 calibration rows", "rows": len(rows)}
    # Linear regression-ish: scale = mean(external) / mean(proxy)
    external = [float(r["external_percent"]) for r in rows]
    prox = [float(r["proxy_score"]) for r in rows if float(r["proxy_score"]) > 0] or [1.0]
    scale = max(0.25, min(4.0, (sum(external) / len(external)) / (sum(prox) / len(prox))))
    weights_path = proxy.ASSETS / "weights.json"
    current = proxy.weights().copy()
    current["calibration_scale"] = round(scale, 4)
    current["hand_set"] = False
    if weights_path.parent.is_dir():
        weights_path.write_text(json.dumps(current, indent=2), encoding="utf-8")
    proxy.weights.cache_clear()
    return {"updated": True, "rows": len(rows), "scale": current["calibration_scale"]}


def feature_summary() -> list[str]:
    return list(FEATURES)
