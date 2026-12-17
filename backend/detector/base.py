"""Pluggable style-signal detector interface.

Every backbone returns one raw scalar in ``0..100`` (higher = more AI-like
pattern evidence). Calibration maps that scalar to a probability. The
interface is deliberately small so a future transformer backbone can be
dropped in without touching the API or the UI.

This is a style signal. It is not an authorship verdict, not a commercial
detector score, and never a pass/fail decision.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class Backbone(Protocol):
    """A raw scorer. Implementations must be deterministic."""

    name: str
    version: str

    def score(self, text: str) -> float:
        """Return a raw AI-pattern score in 0..100."""
        ...


@dataclass(frozen=True)
class WindowScore:
    start: int
    end: int
    words: int
    raw_score: float
    p_ai: float | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "start": self.start,
            "end": self.end,
            "words": self.words,
            "raw_score": round(self.raw_score, 3),
            "p_ai": self.p_ai,
        }


@dataclass(frozen=True)
class SentenceSignal:
    index: int
    start: int
    end: int
    text: str
    raw_score: float
    pattern_share: float
    tells: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "start": self.start,
            "end": self.end,
            "text": self.text,
            "raw_score": round(self.raw_score, 3),
            "pattern_share": round(self.pattern_share, 4),
            "tells": list(self.tells),
            # Sentence values are raw pattern intensity. Calibration was fit
            # on document windows, so applying it per sentence would be fake
            # precision.
            "calibrated": False,
        }


@dataclass
class StylePrediction:
    p_ai: float | None
    p_human: float | None
    confidence: float
    uncertainty_band: dict[str, Any]
    per_sentence: list[SentenceSignal]
    model_version: str
    calibrated: bool
    raw_score: float | None
    windows: list[WindowScore]
    aggregation: str
    headline: str
    note: str
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "p_ai": self.p_ai,
            "p_human": self.p_human,
            "confidence": self.confidence,
            "uncertainty_band": self.uncertainty_band,
            "per_sentence": [item.as_dict() for item in self.per_sentence],
            "model_version": self.model_version,
            "calibrated": self.calibrated,
            "raw_score": round(self.raw_score, 3) if self.raw_score is not None else None,
            "windows": [item.as_dict() for item in self.windows],
            "aggregation": self.aggregation,
            "headline": self.headline,
            "note": self.note,
            "reasons": list(self.reasons),
        }
