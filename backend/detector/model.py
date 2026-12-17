"""The calibrated style signal.

Pipeline: sentence spans -> sliding windows -> raw backbone score per window
-> isotonic calibration -> probability aggregate with a bootstrap band. The
per-sentence values stay raw pattern intensity; only the document-level
probability is calibrated.

The default backbone is Phrasia's existing local pattern engine. A
transformer backbone can implement ``base.Backbone`` later; none is loaded
here, and the output never claims one was.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.detector.base import (
    Backbone,
    SentenceSignal,
    StylePrediction,
    WindowScore,
)
from backend.detector.calibration import IsotonicCalibrator
from backend.engine import proxy, sentences
from backend.engine.skill import scan as skill_scan

DATA = Path(__file__).resolve().parent / "data"
CALIBRATION_PATH = DATA / "calibration.v1.json"

WINDOW_WORDS = 300
WINDOW_STRIDE = 150
MIN_WINDOW_WORDS = 40
BOOTSTRAP_ITERATIONS = 100
BAND_CONFIDENCE = 0.90
BAND_LEVELS = ((0.20, "high"), (0.40, "medium"))

NOTE = (
    "This is a style signal, not an authorship verdict, and not a commercial "
    "detector score."
)
AGGREGATION = (
    "Word-weighted mean of calibrated window probabilities "
    f"({WINDOW_WORDS}-word windows, {WINDOW_STRIDE}-word stride)."
)


class HeuristicBackbone:
    """The existing local pattern engine as a raw 0-100 scorer."""

    name = "heuristic-proxy"
    version = "proxy.v1"

    def score(self, text: str) -> float:
        return float(proxy.score(text or "").get("score", 0.0))


def _sentence_spans(text: str) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    cursor = 0
    for piece in sentences.split(text):
        content = piece.rstrip()
        if content:
            spans.append((cursor, cursor + len(content), content))
        cursor += len(piece)
    if not spans and text.strip():
        stripped = text.strip()
        start = text.find(stripped)
        spans.append((start, start + len(stripped), stripped))
    return spans


def _words(text: str) -> int:
    return len(text.split())


def _window_spans(text: str) -> list[tuple[int, int]]:
    units = _sentence_spans(text)
    if not units:
        return []
    counts = [_words(unit[2]) for unit in units]
    windows: list[tuple[int, int]] = []
    start = 0
    while start < len(units):
        total = 0
        end = start
        while end < len(units) and total < WINDOW_WORDS:
            total += counts[end]
            end += 1
        windows.append((units[start][0], units[end - 1][1]))
        if end >= len(units):
            break
        consumed = 0
        next_start = start
        while next_start < end and consumed < WINDOW_STRIDE:
            consumed += counts[next_start]
            next_start += 1
        start = max(start + 1, next_start)
    if len(windows) > 1:
        last_start, last_end = windows[-1]
        if _words(text[last_start:last_end]) < MIN_WINDOW_WORDS:
            previous_start, _ = windows[-2]
            windows[-2:] = [(previous_start, last_end)]
    return windows


class StyleSignalDetector:
    def __init__(
        self,
        backbone: Backbone | None = None,
        calibration_path: Path | str = CALIBRATION_PATH,
    ) -> None:
        self.backbone: Backbone = backbone or HeuristicBackbone()
        self.calibration_path = Path(calibration_path)
        self._calibrator: IsotonicCalibrator | None = None
        self._artifact: dict[str, Any] | None = None
        self._load()

    def _load(self) -> None:
        if not self.calibration_path.is_file():
            return
        artifact = json.loads(self.calibration_path.read_text(encoding="utf-8"))
        points = [
            (float(pair[0]), float(pair[1]))
            for pair in artifact.get("isotonic_points") or []
        ]
        if not points:
            return
        self._artifact = artifact
        self._calibrator = IsotonicCalibrator(points)

    @property
    def model_version(self) -> str:
        if self._artifact is None:
            return f"phrasia-style-signal/1.0.0 ({self.backbone.name}, uncalibrated)"
        digest = hashlib.sha256(
            json.dumps(self._artifact, sort_keys=True).encode("utf-8")
        ).hexdigest()[:8]
        return (
            f"phrasia-style-signal/1.0.0 "
            f"({self.backbone.name}+isotonic:{digest})"
        )

    @property
    def calibrated(self) -> bool:
        return self._calibrator is not None

    def _band(self, xs: list[float], weights: list[int]) -> dict[str, Any]:
        if self._calibrator is None or not xs:
            return {
                "low": None,
                "high": None,
                "width": 1.0,
                "level": "low",
                "method": "unavailable: no calibration artifact",
            }
        low, high = self._calibrator.bootstrap_aggregate(
            xs,
            weights,
            iterations=BOOTSTRAP_ITERATIONS,
            confidence=BAND_CONFIDENCE,
            seed=12345,
        )
        if low is None or high is None:
            return {
                "low": None,
                "high": None,
                "width": 1.0,
                "level": "low",
                "method": "unavailable: bootstrap failed",
            }
        width = round(high - low, 4)
        level = "low"
        for limit, name in BAND_LEVELS:
            if width <= limit:
                level = name
                break
        extrapolated = any(self._calibrator.extrapolates(x) for x in xs)
        return {
            "low": low,
            "high": high,
            "width": width,
            "level": level,
            "method": (
                f"nonparametric bootstrap of the isotonic fit, "
                f"{int(BAND_CONFIDENCE * 100)}%, {BOOTSTRAP_ITERATIONS} resamples"
            ),
            "calibration_n": len(self._artifact["isotonic_points"]) if self._artifact else 0,
            "extrapolated": extrapolated,
        }

    def predict(self, text: str) -> dict[str, Any]:
        source = text or ""
        spans = _sentence_spans(source)

        raw_sentences = [
            float(proxy.sentence_score(unit))
            for _, _, unit in spans
        ]
        total_raw = sum(raw_sentences) or 1.0
        per_sentence: list[SentenceSignal] = []
        for index, ((start, end, unit), raw) in enumerate(zip(spans, raw_sentences), start=1):
            tells = [
                str(tell.get("id"))
                for tell in skill_scan.scan(unit, gated=False)
            ]
            per_sentence.append(
                SentenceSignal(
                    index=index,
                    start=start,
                    end=end,
                    text=unit,
                    raw_score=raw,
                    pattern_share=raw / total_raw,
                    tells=tells,
                )
            )

        window_spans = _window_spans(source)
        windows: list[WindowScore] = []
        for start, end in window_spans:
            chunk = source[start:end]
            raw = self.backbone.score(chunk)
            probability = (
                self._calibrator.predict(raw) if self._calibrator is not None else None
            )
            windows.append(
                WindowScore(
                    start=start,
                    end=end,
                    words=_words(chunk),
                    raw_score=raw,
                    p_ai=round(probability, 4) if probability is not None else None,
                )
            )

        reasons: list[str] = []
        if not source.strip():
            reasons.append("empty text")
        if self._calibrator is None:
            reasons.append("calibration artifact missing")

        p_ai: float | None = None
        band = self._band([], [])
        if windows and self._calibrator is not None:
            weights = [max(1, window.words) for window in windows]
            total = sum(weights)
            p_ai = round(
                sum((window.p_ai or 0.0) * weight for window, weight in zip(windows, weights))
                / total,
                4,
            )
            band = self._band([window.raw_score for window in windows], weights)

        p_human = round(1.0 - p_ai, 4) if p_ai is not None else None
        width = band.get("width")
        confidence = round(max(0.0, min(1.0, 1.0 - float(width))), 3) if width is not None else 0.0

        if p_ai is None:
            headline = "Style signal unavailable: paste some text to analyze."
        else:
            half = round((float(band["high"]) - float(band["low"])) / 2.0 * 100)
            headline = (
                f"Style signal: {round(p_ai * 100)}% likelihood of AI-like style "
                f"(±{half}). May misclassify casual or non-native writing."
            )

        prediction = StylePrediction(
            p_ai=p_ai,
            p_human=p_human,
            confidence=confidence,
            uncertainty_band=band,
            per_sentence=per_sentence,
            model_version=self.model_version,
            calibrated=self._calibrator is not None,
            raw_score=(
                sum(window.raw_score * max(1, window.words) for window in windows)
                / sum(max(1, window.words) for window in windows)
                if windows
                else None
            ),
            windows=windows,
            aggregation=AGGREGATION,
            headline=headline,
            note=NOTE,
            reasons=reasons,
        )
        return prediction.as_dict()


@lru_cache(maxsize=1)
def get_detector() -> StyleSignalDetector:
    return StyleSignalDetector()


def predict(text: str) -> dict[str, Any]:
    return get_detector().predict(text)
