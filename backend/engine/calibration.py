"""Calibration log for manual checks in real third-party detectors.

Stored in local SQLite only. No network. Log-only by design: the local
pattern signal (proxy) is never scaled to, or trained on, external
detector percentages.
"""
from __future__ import annotations

from typing import Any

from backend.db import repository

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
    owner_id: str | None = None,
) -> int:
    return repository.add_calibration(
        detector_name=detector_name,
        external_percent=external_percent,
        flagged_sentences=flagged_sentences,
        proxy_score=proxy_score,
        feature_snapshot=feature_snapshot or {},
        owner_id=owner_id,
    )


def calibrate(limit: int = 500, owner_id: str | None = None) -> dict[str, Any]:
    """Manual-log summary only.

    The proxy is a local pattern signal, not a commercial detector score,
    so external percentages are never used to scale or retrain it. Rows are
    kept in SQLite as a research log; the mean ratio is diagnostic only.
    """
    rows = repository.list_calibration(limit=limit, owner_id=owner_id)
    if len(rows) < 2:
        return {"updated": False, "reason": "need at least 2 calibration rows", "rows": len(rows)}
    external = [float(r["external_percent"]) for r in rows]
    prox = [float(r["proxy_score"]) for r in rows if float(r["proxy_score"]) > 0] or [1.0]
    # Diagnostic only: this ratio is never applied as a detector scale.
    ratio = max(0.25, min(4.0, (sum(external) / len(external)) / (sum(prox) / len(prox))))
    return {
        "updated": False,
        "reason": "log only: the local pattern signal is not scaled to external detector scores",
        "rows": len(rows),
        "diagnostic_mean_ratio": round(ratio, 4),
    }


def feature_summary() -> list[str]:
    return list(FEATURES)
