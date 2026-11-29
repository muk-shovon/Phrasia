"""Local proxy detector in the same macro -> sentence -> micro shape.

This is NOT a real detector. The output score is an AI-signal score (0-100):
0 = nothing AI-like, high = many AI-style signals. The target score stops
rewriting when score <= target. It is not any commercial detector's score.
"""
from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path
from statistics import pstdev
from typing import Any

from backend.engine import sentences
from backend.engine.skill import scan as skill_scan

ASSETS = Path(__file__).resolve().parent / "assets"
_WORD = re.compile(r"[a-z][a-z']+")
_CONNECTORS = {
    "however", "therefore", "moreover", "furthermore", "additionally",
    "consequently", "nevertheless", "nonetheless", "ultimately", "also",
    "thus", "hence", "meanwhile", "instead", "overall", "additionally",
}
_HEDGES = {"may", "might", "could", "can", "should", "often", "usually", "sometimes", "perhaps", "probably"}
_QUANTIFIERS = {"all", "always", "any", "both", "each", "every", "few", "many", "much", "never", "none", "often", "several", "some", "usually", "various", "very"}
_INTENSIFIERS = {"very", "really", "quite", "extremely", "incredibly", "highly", "significantly", "remarkably", "undoubtedly", "clearly"}


def _asset(name: str, default: Any) -> Any:
    path = ASSETS / name
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


@lru_cache(maxsize=1)
def weights() -> dict[str, Any]:
    return _asset("weights.json", {
        "macro": {"burstiness": 0.16, "diversity": 0.10, "commonness": 0.10,
                  "uniformity": 0.08, "connector": 0.08, "triad": 0.06,
                  "punctuation": 0.05, "lexicon": 0.12},
        "sentence": {"length": 0.08, "opener": 0.06, "lexicon": 0.14,
                     "triad": 0.05, "predictability": 0.12, "negative_parallel": 0.04,
                     "similarity": 0.06},
        "micro": {"function": 0.05, "ngrams": 0.05, "hedge_quantifier": 0.04,
                  "start_diversity": 0.05, "punctuation": 0.04},
        "hand_set": True,
    })


@lru_cache(maxsize=1)
def frequency() -> dict[str, int]:
    return _asset("word_frequency.json", {})


@lru_cache(maxsize=1)
def common_bigrams() -> set[str]:
    return set(_asset("common_bigrams.json", []))


def _tokens(text: str) -> list[str]:
    return _WORD.findall((text or "").lower())


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, round(value, 1)))


def _cv(lengths: list[int]) -> float:
    if len(lengths) < 2:
        return 0.0
    mean = sum(lengths) / len(lengths)
    return pstdev(lengths) / mean if mean else 0.0


def _diversity(tokens: list[str]) -> float:
    return len(set(tokens)) / max(len(tokens), 1)


def _commonness(tokens: list[str]) -> float:
    if not tokens:
        return 0.0
    freq = frequency()
    if not freq:
        return 0.3
    scores = [1.0 if freq.get(word, 0) else 0.0 for word in tokens]
    return sum(scores) / len(scores)


def _triads(text: str) -> int:
    return len(re.findall(r"\b\w+,\s+\w+,\s+(?:and\s+)?\w+", text or ""))


def _sentence_features(sentence: str, options: dict[str, Any]) -> dict[str, Any]:
    tokens = _tokens(sentence)
    length = len(tokens)
    hits = len(skill_scan.scan(sentence, options, gated=False))
    bigrams = [" ".join(tokens[i:i + 2]) for i in range(max(len(tokens) - 1, 0))]
    stock = sum(1 for b in bigrams if b in common_bigrams())
    negative_parallel = bool(re.search(r"\bnot\s+\w+\b.*\b\w+", sentence, re.I)) and hits > 0
    opener = tokens[0] if tokens else ""
    return {
        "length": length,
        "opener": opener,
        "hits": hits,
        "triad": bool(_triads(sentence)),
        "negative_parallel": negative_parallel,
        "predictability": min(1.0, stock / max(len(bigrams), 1) + _commonness(tokens) * 0.5),
        "hedge": sum(1 for t in tokens if t in _HEDGES),
        "quantifier": sum(1 for t in tokens if t in _QUANTIFIERS),
    }


def sentence_score(sentence: str, options: dict[str, Any] | None = None) -> float:
    opts = options or {"replace_dashes": True, "straight_quotes": True}
    f = _sentence_features(sentence, opts)
    w = weights()["sentence"]
    ai = (
        min(100.0, f["hits"] * 25) * w["lexicon"]
        + (100 if f["triad"] else 0) * w["triad"]
        + f["predictability"] * 100 * w["predictability"]
        + (100 if f["negative_parallel"] else 0) * w["negative_parallel"]
    )
    return _clamp(ai * 4.0)


def score(text: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
    opts = options or {"replace_dashes": True, "straight_quotes": True}
    units = sentences.texts(text or "")
    if not units:
        return {"score": 0.0, "macro": {}, "sentences": [], "micro": {}, "heatmap": []}
    lengths = [len(_tokens(s)) for s in units]
    tokens = _tokens(text)
    openers = [_tokens(s)[0] if _tokens(s) else "" for s in units]
    hits = [len(skill_scan.scan(s, opts, gated=False)) for s in units]
    all_tells = skill_scan.scan(text or "", opts, gated=False)
    total_words = max(len(tokens), 1)

    cv = _cv(lengths)
    diversity = _diversity(tokens)
    commonness = _commonness(tokens)
    uniformity = 1.0 / (1.0 + (pstdev(lengths) if len(lengths) > 1 else 0))
    connector_density = sum(1 for t in tokens if t in _CONNECTORS) * 100 / total_words
    triad_count = _triads(text)
    punctuation = {
        "em_dash": (text.count("—") + text.count("–")) * 100 / total_words,
        "colon": text.count(":") * 100 / total_words,
        "parentheses": text.count("(") * 100 / total_words,
    }
    lexicon_density = sum(hits) * 100 / total_words
    opener_diversity = len(set(openers)) / max(len(openers), 1)

    mw = weights()["macro"]
    macro_score = _clamp(
        max(0.0, 0.45 - cv) * 100 * mw["burstiness"]
        + max(0.0, 0.75 - diversity) * 100 * mw["diversity"]
        + commonness * 100 * mw["commonness"]
        + uniformity * 100 * mw["uniformity"]
        + min(100.0, connector_density * 20) * mw["connector"]
        + min(100.0, triad_count * 25) * mw["triad"]
        + min(100.0, sum(punctuation.values()) * 10) * mw["punctuation"]
        + min(100.0, lexicon_density * 10) * mw["lexicon"]
    ) * 4.0

    per_sentence = [
        {"text": s, "score": sentence_score(s, opts), "hits": hits[i], "length": lengths[i], "opener": openers[i]}
        for i, s in enumerate(units)
    ]
    sentence_avg = sum(p["score"] for p in per_sentence) / len(per_sentence)

    # Micro signals.
    bigrams = [" ".join(tokens[i:i + 2]) for i in range(max(len(tokens) - 1, 0))]
    trigrams = [" ".join(tokens[i:i + 3]) for i in range(max(len(tokens) - 2, 0))]
    repeated_bigrams = sum(1 for b in set(bigrams) if bigrams.count(b) > 1)
    repeated_trigrams = sum(1 for t in set(trigrams) if trigrams.count(t) > 1)
    micro = {
        "repeated_bigrams": repeated_bigrams,
        "repeated_trigrams": repeated_trigrams,
        "hedge_density": sum(1 for t in tokens if t in _HEDGES) * 100 / total_words,
        "quantifier_density": sum(1 for t in tokens if t in _QUANTIFIERS) * 100 / total_words,
        "intensifier_density": sum(1 for t in tokens if t in _INTENSIFIERS) * 100 / total_words,
        "start_diversity": opener_diversity,
        "stock_bigram_share": sum(1 for b in bigrams if b in common_bigrams()) / max(len(bigrams), 1),
    }
    microw = weights()["micro"]
    micro_score = _clamp(
        min(100.0, repeated_bigrams * 20) * microw["ngrams"]
        + min(100.0, repeated_trigrams * 25) * microw["ngrams"]
        + min(100.0, micro["hedge_density"] + micro["quantifier_density"]) * microw["hedge_quantifier"]
        + max(0.0, 1 - opener_diversity) * 100 * microw["start_diversity"]
        + micro["stock_bigram_share"] * 100 * microw["ngrams"]
    ) * 4.0

    macro_out = {
        "sentence_length_cv": round(cv, 3),
        "vocabulary_diversity": round(diversity, 3),
        "average_word_commonness": round(commonness, 3),
        "paragraph_uniformity": round(uniformity, 3),
        "connector_density": round(connector_density, 3),
        "triad_count": triad_count,
        "punctuation": punctuation,
        "ai_lexicon_density": round(lexicon_density, 3),
        "score": macro_score,
    }
    total = _clamp(macro_score * 0.45 + sentence_avg * 0.35 + micro_score * 0.20)
    return {
        "score": total,
        "macro": macro_out,
        "sentence": {"average": round(sentence_avg, 1)},
        "sentences": per_sentence,
        "micro": micro,
        "micro_score": micro_score,
        "sentence_score": sentence_avg,
        "heatmap": [{"index": i + 1, "score": p["score"], "text": p["text"]} for i, p in enumerate(per_sentence)],
        "tells": [t.get("id") for t in all_tells],
        "hand_set_weights": bool(weights().get("hand_set")),
    }
