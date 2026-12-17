"""Meaning-safe N-best reranking.

Hard fact violations are a **filter**, never a weighted term: a candidate with
any hard ledger issue is dropped before scoring. Survivors get a weighted
score whose components are all configurable:

- ``human_probability``: calibrated human probability from the style signal
  (1 - p_ai). This is the term the product previously weighted at 0.06.
- ``meaning``: Phrasia's ledger-based meaning score.
- ``fluency``: grammar sanity plus naturalness.
- ``style_drift``: length change from the source.
- ``burstiness``: sentence-length variation.
- ``soft_penalty``: penalizes soft ledger warnings.

The score is a review aid. It never declares authorship and never overrides
the hard filter.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from statistics import mean, pstdev
from typing import Any, Callable, Iterable, Protocol

import yaml

from backend.core import fact_ledger, quality
from backend.engine import sentences

WEIGHT_KEYS = (
    "human_probability", "meaning", "fluency",
    "style_drift", "burstiness", "soft_penalty",
)
WEIGHTS_PATH = Path(__file__).resolve().parents[2] / "configs" / "rerank_weights.yaml"


def load_weights(path: str | Path | None = None) -> dict[str, float]:
    """Load and schema-validate the shipped reranker weights.

    Exactly the six known components, each a number in [0, 1], with a
    positive total. Anything else is a config error, not a silent default.
    """
    file = Path(path) if path is not None else WEIGHTS_PATH
    raw = yaml.safe_load(file.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise ValueError("configs/rerank_weights.yaml must carry version: 1")
    weights = raw.get("weights")
    if not isinstance(weights, dict):
        raise ValueError("configs/rerank_weights.yaml needs a weights mapping")
    unknown = set(weights) - set(WEIGHT_KEYS)
    missing = [key for key in WEIGHT_KEYS if key not in weights]
    if unknown:
        raise ValueError(f"Unknown rerank weights: {sorted(unknown)}")
    if missing:
        raise ValueError(f"Missing rerank weights: {missing}")
    out: dict[str, float] = {}
    for key in WEIGHT_KEYS:
        value = weights[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"Rerank weight {key} must be a number")
        if not 0.0 <= float(value) <= 1.0:
            raise ValueError(f"Rerank weight {key} must be between 0 and 1")
        out[key] = float(value)
    if sum(out.values()) <= 0:
        raise ValueError("Rerank weights must have a positive total")
    return out


DEFAULT_WEIGHTS: dict[str, float] = load_weights()


class Detector(Protocol):
    def predict(self, text: str) -> dict[str, Any]: ...


@dataclass(frozen=True)
class RerankWeights:
    human_probability: float = DEFAULT_WEIGHTS["human_probability"]
    meaning: float = DEFAULT_WEIGHTS["meaning"]
    fluency: float = DEFAULT_WEIGHTS["fluency"]
    style_drift: float = DEFAULT_WEIGHTS["style_drift"]
    burstiness: float = DEFAULT_WEIGHTS["burstiness"]
    soft_penalty: float = DEFAULT_WEIGHTS["soft_penalty"]

    @classmethod
    def from_dict(cls, values: dict[str, Any] | None) -> "RerankWeights":
        if not values:
            return cls()
        known = {key: float(values[key]) for key in DEFAULT_WEIGHTS if key in values}
        return cls(**known)

    def as_dict(self) -> dict[str, float]:
        return asdict(self)

    @property
    def total(self) -> float:
        return sum(self.as_dict().values())


@dataclass
class ScoredCandidate:
    text: str
    score: float
    components: dict[str, float]
    hard_codes: list[str] = field(default_factory=list)
    soft_codes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "score": round(self.score, 3),
            "components": {key: round(value, 3) for key, value in self.components.items()},
            "hard_codes": list(self.hard_codes),
            "soft_codes": list(self.soft_codes),
        }


@dataclass
class RerankResult:
    kept: list[ScoredCandidate]
    dropped: list[ScoredCandidate]

    @property
    def best(self) -> ScoredCandidate | None:
        return self.kept[0] if self.kept else None


def hard_codes(source: str, candidate: str) -> list[str]:
    return sorted({issue.code for issue in fact_ledger.hard_issues(source, candidate)})


def _soft_codes(source: str, candidate: str) -> list[str]:
    return sorted(
        {
            issue.code
            for issue in fact_ledger.validate(source, candidate)
            if issue.severity == "soft"
        }
    )


def _burstiness(text: str) -> float:
    lengths = [len(unit.split()) for unit in sentences.texts(text) if unit.strip()]
    if len(lengths) < 2:
        return 0.0
    average = mean(lengths)
    if average <= 0:
        return 0.0
    return min(100.0, (pstdev(lengths) / average) / 0.45 * 100.0)


def _drift(source: str, candidate: str) -> float:
    source_words = len(source.split())
    candidate_words = len(candidate.split())
    if source_words == 0:
        return 0.0
    ratio = candidate_words / source_words
    return max(0.0, 100.0 - abs(ratio - 1.0) * 200.0)


def _style_drift(source: str, candidate: str, over_edit: float) -> float:
    """Length drift and over-edit together: both are style damage."""
    return max(0.0, 0.5 * _drift(source, candidate) + 0.5 * (100.0 - over_edit))


def score_candidate(
    source: str,
    candidate: str,
    *,
    weights: RerankWeights | None = None,
    detector: Detector | None = None,
    semantic: Callable[[str, str], float | None] | None = None,
    purpose: str = "general",
    register: str = "neutral",
    strength: str = "standard",
) -> ScoredCandidate:
    """Score one candidate. Hard violations are recorded, not weighted in."""
    weights = weights or RerankWeights()
    hard = hard_codes(source, candidate)
    soft = _soft_codes(source, candidate)

    signals = quality.signals(
        source,
        candidate,
        purpose=purpose,
        register=register,
        strength=strength,
    )
    if detector is None:
        from backend.detector import get_detector

        detector = get_detector()
    prediction = detector.predict(candidate)
    p_ai = prediction.get("p_ai")
    human_probability = (
        (1.0 - float(p_ai)) * 100.0 if p_ai is not None else 50.0
    )
    components = {
        "human_probability": human_probability,
        "meaning": signals.meaning_score,
        "fluency": signals.grammar_score * 0.5 + signals.naturalness_score * 0.5,
        "style_drift": _style_drift(source, candidate, signals.over_edit_score),
        "burstiness": _burstiness(candidate),
        "soft_penalty": max(0.0, 100.0 - 10.0 * len(soft)),
    }
    if semantic is not None:
        value = semantic(source, candidate)
        if value is not None:
            components["semantic"] = max(0.0, min(1.0, float(value))) * 100.0

    total = sum(getattr(weights, key, 0.0) for key in DEFAULT_WEIGHTS)
    weighted = sum(
        getattr(weights, key, 0.0) * components[key] for key in DEFAULT_WEIGHTS
    )
    if "semantic" in components:
        # The semantic adapter reuses the meaning weight: no hidden extra weight.
        weighted += weights.meaning * components["semantic"]
        total += weights.meaning
    score = weighted / total if total else 0.0
    return ScoredCandidate(
        text=candidate,
        score=score,
        components=components,
        hard_codes=hard,
        soft_codes=soft,
    )


def rerank(
    source: str,
    candidates: Iterable[str],
    *,
    weights: RerankWeights | None = None,
    detector: Detector | None = None,
    semantic: Callable[[str, str], float | None] | None = None,
    purpose: str = "general",
    register: str = "neutral",
    strength: str = "standard",
) -> RerankResult:
    """Filter hard violations, then order survivors by the weighted score.

    Ties break on the candidate text so the result is deterministic.
    """
    seen: set[str] = set()
    scored: list[ScoredCandidate] = []
    for text in candidates:
        candidate = (text or "").strip()
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        scored.append(
            score_candidate(
                source,
                candidate,
                weights=weights,
                detector=detector,
                semantic=semantic,
                purpose=purpose,
                register=register,
                strength=strength,
            )
        )
    kept = sorted(
        (item for item in scored if not item.hard_codes),
        key=lambda item: (-item.score, item.text),
    )
    dropped = sorted(
        (item for item in scored if item.hard_codes),
        key=lambda item: item.text,
    )
    return RerankResult(kept=kept, dropped=dropped)
