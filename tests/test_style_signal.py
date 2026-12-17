"""Tests for the calibrated style-signal detector.

No provider is involved. The detector is local and deterministic.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from backend.detector import get_detector, predict
from backend.detector.calibration import (
    IsotonicCalibrator,
    auprc,
    auroc,
    brier,
    ece,
    metric_block,
    wilson_interval,
)

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = ROOT / "backend" / "detector" / "data" / "calibration.v1.json"
HEADLINE = re.compile(
    r"^Style signal: \d+% likelihood of AI-like style "
    r"\(±\d+\)\. May misclassify casual or non-native writing\.$"
)

AI_LIKE = (
    "In today's fast-paced world, it is important to note that this approach is "
    "incredibly vital. Furthermore, it plays a crucial role in fostering "
    "innovation. Additionally, it boasts a robust and seamless set of features."
)
PLAIN = "Ana opened the notebook on the train and wrote the date at the top."


def test_isotonic_is_monotone_and_bounded() -> None:
    points = [(0, 0), (1, 0), (2, 1), (3, 0), (4, 1), (5, 1)]
    calibrator = IsotonicCalibrator(points)
    values = [calibrator.predict(x) for x in (0, 1, 2, 3, 4, 5, 99)]
    assert values == sorted(values)
    assert all(0.0 < value < 1.0 for value in values)


def test_isotonic_clamps_instead_of_claiming_certainty() -> None:
    calibrator = IsotonicCalibrator([(1.0, 0.0)] * 50 + [(9.0, 1.0)] * 50)
    assert calibrator.predict(-10) >= 0.01
    assert calibrator.predict(1000) <= 0.99
    assert calibrator.extrapolates(-10) is True
    assert calibrator.extrapolates(5) is False


def test_bootstrap_band_is_deterministic_and_ordered() -> None:
    calibrator = IsotonicCalibrator(
        [(float(x), 1.0 if x > 60 else 0.0) for x in range(0, 100, 3)]
    )
    first = calibrator.bootstrap_aggregate([10.0, 70.0], [1, 1], iterations=60, seed=7)
    second = calibrator.bootstrap_aggregate([10.0, 70.0], [1, 1], iterations=60, seed=7)
    assert first == second
    low, high = first
    assert low is not None and high is not None
    assert 0.0 <= low <= high <= 1.0


def test_ranking_metrics_on_known_cases() -> None:
    labels = [0, 0, 1, 1]
    assert auroc(labels, [0.1, 0.2, 0.8, 0.9]) == 1.0
    assert auroc(labels, [0.9, 0.8, 0.2, 0.1]) == 0.0
    assert auroc([0, 1], [0.5, 0.5]) == 0.5
    assert auroc([0, 0], [0.1, 0.2]) is None
    assert auprc(labels, [0.1, 0.2, 0.8, 0.9]) == 1.0


def test_probability_metrics_on_known_cases() -> None:
    labels = [0, 0, 1, 1]
    assert brier(labels, [0.0, 0.0, 1.0, 1.0]) == 0.0
    assert ece(labels, [0.0, 0.0, 1.0, 1.0], bins=2) == 0.0
    miscalibrated = ece(labels, [0.5, 0.5, 0.5, 0.5], bins=2)
    assert miscalibrated is not None and miscalibrated > 0.4
    block = metric_block(labels, [0.1, 0.2, 0.8, 0.9])
    assert block["n"] == 4 and block["positives"] == 2
    assert block["auroc"] == 1.0


def test_wilson_interval_brackets_the_rate() -> None:
    low, high = wilson_interval(0, 10)
    assert low == 0.0 and high < 0.35
    low, high = wilson_interval(5, 10)
    assert low < 0.5 < high


def test_prediction_interface_shape() -> None:
    result = predict(AI_LIKE)
    for key in (
        "p_ai",
        "p_human",
        "confidence",
        "uncertainty_band",
        "per_sentence",
        "model_version",
    ):
        assert key in result
    assert result["calibrated"] is True
    assert result["p_ai"] is not None
    assert 0.0 < result["p_ai"] < 1.0
    assert result["p_ai"] + result["p_human"] == pytest.approx(1.0)
    band = result["uncertainty_band"]
    assert band["level"] in {"high", "medium", "low"}
    assert band["low"] <= band["high"]
    assert HEADLINE.match(result["headline"]), result["headline"]
    assert result["p_ai"] > predict(PLAIN)["p_ai"]


def test_prediction_is_deterministic() -> None:
    assert predict(AI_LIKE) == predict(AI_LIKE)


def test_empty_text_has_no_probability() -> None:
    result = predict("")
    assert result["p_ai"] is None
    assert result["p_human"] is None
    assert result["headline"].startswith("Style signal unavailable")


def test_per_sentence_values_are_not_claimed_calibrated() -> None:
    result = predict(AI_LIKE + " " + PLAIN)
    assert len(result["per_sentence"]) >= 2
    for item in result["per_sentence"]:
        assert item["calibrated"] is False
        assert 0.0 <= item["pattern_share"] <= 1.0


def test_long_text_uses_multiple_windows() -> None:
    text = " ".join([AI_LIKE] * 10)
    result = predict(text)
    assert len(result["windows"]) > 1
    assert all(window["words"] > 0 for window in result["windows"])
    assert "Word-weighted mean" in result["aggregation"]


def test_calibration_artifact_was_fit_on_dev_only() -> None:
    artifact = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    assert artifact["split"] == "dev"
    assert artifact["backbone"] == "heuristic-proxy"
    assert len(artifact["isotonic_points"]) > 100
    assert artifact["metrics"]["cross_validated"]["ece"] is not None
    # The held-out split must never appear in the fitting artifact.
    assert "heldout" not in json.dumps(artifact).lower()


def test_api_report_includes_the_style_signal(client) -> None:
    response = client.post("/api/detector/check", json={"text": AI_LIKE})
    assert response.status_code == 200
    report = response.json()
    assert "style_signal" in report
    signal = report["style_signal"]
    assert HEADLINE.match(signal["headline"])
    assert "p_ai" in signal and "uncertainty_band" in signal
    # Never a pass/fail verdict: no decision fields, only a probability.
    assert "passed" not in signal
    assert "verdict" not in signal
    assert "label" not in signal
    assert "not an authorship verdict" in signal["note"]


def test_detector_is_cached() -> None:
    assert get_detector() is get_detector()
