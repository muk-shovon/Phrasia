"""Locally trained, pure-Python ML model used for rewrite candidate selection.

The artifact (``data/ml_model.json.gz``) is produced by
``python -m backend.engine.train`` from the public-domain corpus. It contains:

- a pruned, interpolated trigram language model over the training books;
- a standardized logistic-regression naturalness classifier trained on real
  book sentences (positive) versus pattern-injected / corrupted variants
  (negative).

This is classical statistical ML, not a generative LLM: the deterministic rule
engine proposes meaning-safe rewrite candidates, and the trained model scores
them. Every candidate still passes the local fact ledger and validators.
"""
from __future__ import annotations

import gzip
import json
import math
import os
import re
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parent / "data"
MODEL_PATH = DATA / "ml_model.json.gz"

_WORD = re.compile(r"[A-Za-z0-9']+")
_FUNCTION_WORDS = frozenset(
    "a an the and or but if then than that this these those of to in on at for "
    "from by with as is are was were be been being it its he she they them his "
    "her their we you i not no nor so yet do does did have has had will would "
    "can could may might must shall should there here when where which who whom "
    "whose what how why".split()
)

FEATURES = (
    "lm_delta",
    "lm_mean",
    "pattern_delta",
    "pattern_count",
    "length_window",
    "length_delta",
    "duplicate_rate",
    "type_token_ratio",
    "function_word_ratio",
    "avg_word_len",
    "tense_delta",
    "tense_match",
)

_PAST_MARKERS = frozenset("was were had did could would should might".split())
_PRESENT_MARKERS = frozenset("is are has have does do can may must".split())
_FUTURE_MARKERS = frozenset(("will", "shall"))

# Interpolation weights (trigram, bigram, unigram) and (bigram, unigram) chosen
# on held-out book sentences: flat n-gram mixing generalizes better than the
# sparse trigram distribution alone.
LM_TRIGRAM_WEIGHTS = (0.4, 0.4, 0.2)
LM_BIGRAM_WEIGHTS = (0.7, 0.3)

_LOCK = threading.Lock()
_LOCAL = threading.local()


def model_path() -> Path:
    override = os.environ.get("PHRASIA_ML_MODEL", "").strip()
    return Path(override) if override else MODEL_PATH


@lru_cache(maxsize=4)
def _load_path(path_text: str, mtime_ns: int) -> dict[str, Any]:
    path = Path(path_text)
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or "lm" not in data or "classifier" not in data:
        raise ValueError("unexpected ML model format")
    return data


def _model() -> dict[str, Any] | None:
    path = model_path()
    try:
        stat = path.stat()
        return _load_path(str(path), stat.st_mtime_ns)
    except Exception:
        return None


def reload() -> None:
    _load_path.cache_clear()


def available() -> bool:
    return _model() is not None


def info() -> dict[str, Any]:
    data = _model()
    if data is None:
        return {
            "configured": False,
            "working": False,
            "state": "not_trained",
            "model": "",
            "detail": "No trained local ML model is installed. Run python -m backend.engine.train after fetching the books.",
            "metrics": {},
            "corpus": {},
        }
    return {
        "configured": True,
        "working": True,
        "state": "working",
        "model": str(data.get("version", "ml-v1")),
        "detail": "In-process Python-trained ML model is ready. No external model server or network is used.",
        "metrics": dict(data.get("metrics") or {}),
        "corpus": dict(data.get("corpus") or {}),
        "trained_at": str(data.get("trained_at") or ""),
    }


def _empty_usage() -> dict[str, Any]:
    return {
        "candidates_scored": 0,
        "candidates_changed": 0,
        "documents": 0,
        "model": "",
    }


def reset_usage() -> None:
    _LOCAL.usage = _empty_usage()


def usage() -> dict[str, Any]:
    current = getattr(_LOCAL, "usage", None) or _empty_usage()
    return {
        "candidates_scored": int(current.get("candidates_scored", 0)),
        "candidates_changed": int(current.get("candidates_changed", 0)),
        "documents": int(current.get("documents", 0)),
        "model": str(current.get("model", "")),
    }


def record_candidates(scored: int, changed: int) -> None:
    """Record that the trained reranker looked at N rule candidates."""
    current = getattr(_LOCAL, "usage", None)
    if current is None:
        current = _LOCAL.usage = _empty_usage()
    current["candidates_scored"] = int(current.get("candidates_scored", 0)) + max(0, scored)
    current["candidates_changed"] = int(current.get("candidates_changed", 0)) + max(0, changed)
    data = _model()
    if data is not None:
        current["model"] = str(data.get("version", "ml-v1"))


def mark_document() -> None:
    current = getattr(_LOCAL, "usage", None)
    if current is None:
        current = _LOCAL.usage = _empty_usage()
    current["documents"] = int(current.get("documents", 0)) + 1
    data = _model()
    if data is not None:
        current["model"] = str(data.get("version", "ml-v1"))


def _record(*, scored: int = 0, changed: int = 0, document: bool = False) -> None:
    current = getattr(_LOCAL, "usage", None)
    if current is None:
        current = _LOCAL.usage = _empty_usage()
    current["candidates_scored"] = int(current.get("candidates_scored", 0)) + scored
    current["candidates_changed"] = int(current.get("candidates_changed", 0)) + changed
    current["documents"] = int(current.get("documents", 0)) + (1 if document else 0)
    data = _model()
    if data is not None:
        current["model"] = str(data.get("version", "ml-v1"))


def tokenize(text: str) -> list[str]:
    return [word.lower() for word in _WORD.findall(text or "")]


def _unigram_logprob(word: str, lm: dict[str, Any], total: int, vocab: int) -> float:
    count = int(lm.get("unigrams", {}).get(word, 0))
    return math.log((count + 0.1) / (total + 0.1 * max(vocab, 1)))


def lm_logprob(text: str, data: dict[str, Any] | None = None) -> float:
    """Mean interpolated trigram log-probability per word (natural log)."""
    model = data if data is not None else _model()
    if model is None:
        return 0.0
    words = tokenize(text)
    if not words:
        return 0.0
    lm = model.get("lm") or {}
    unigrams = lm.get("unigrams") or {}
    bigrams = lm.get("bigrams") or {}
    trigrams = lm.get("trigrams") or {}
    total = max(int(lm.get("total", 0)), 1)
    vocab = max(int(lm.get("vocab_size", 0)), 1)
    total_log = 0.0
    w3, w2, w1 = LM_TRIGRAM_WEIGHTS
    b2, b1 = LM_BIGRAM_WEIGHTS
    for index, word in enumerate(words):
        p1 = _unigram_logprob(word, lm, total, vocab)
        if index == 0:
            total_log += p1
            continue
        first = words[index - 1]
        c1 = int(unigrams.get(first, 0))
        c2 = int(bigrams.get(f"{first} {word}", 0))
        p2 = (c2 / c1) if c1 else math.exp(p1)
        if index == 1:
            total_log += math.log(b2 * p2 + b1 * math.exp(p1)) if p2 > 0 else p1
            continue
        second = words[index - 2]
        c3 = int(trigrams.get(f"{second} {first} {word}", 0))
        bi_ctx = int(bigrams.get(f"{second} {first}", 0))
        p3 = (c3 / bi_ctx) if bi_ctx else 0.0
        p = w3 * p3 + w2 * p2 + w1 * math.exp(p1)
        total_log += math.log(max(p, 1e-12))
    return round(total_log / len(words), 4)


def _pattern_count(text: str) -> int:
    try:
        from backend.engine.skill import scan as skill_scan

        return len(skill_scan.scan(text or ""))
    except Exception:
        return 0


def _duplicate_rate(words: list[str]) -> float:
    if len(words) < 2:
        return 0.0
    dup = sum(1 for a, b in zip(words, words[1:]) if a == b)
    return dup / (len(words) - 1)


def tense_profile(text: str) -> dict[str, float]:
    """Share of past/present/future markers plus continuous (-ing) forms.

    A small heuristic grammar: auxiliaries and common inflections vote for a
    tense, and the shares are normalized so two sentences of different lengths
    are comparable. It does not parse syntax; it is a feature for the trained
    reranker, which decides how much a tense shift should cost.
    """
    words = tokenize(text)
    counts = {"past": 0.0, "present": 0.0, "future": 0.0, "continuous": 0.0}
    for word in words:
        if word in _PAST_MARKERS or (word.endswith("ed") and len(word) > 4):
            counts["past"] += 1.0
        if word in _PRESENT_MARKERS or (
            word.endswith("s") and not word.endswith("ss") and len(word) > 3
        ):
            counts["present"] += 1.0
        if word in _FUTURE_MARKERS:
            counts["future"] += 1.0
        if word.endswith("ing") and len(word) > 5:
            counts["continuous"] += 1.0
    total = sum(counts.values())
    if total <= 0:
        return {key: 0.0 for key in counts}
    return {key: value / total for key, value in counts.items()}


def _tense_dominant(profile: dict[str, float]) -> str:
    tense = ("past", "present", "future")
    best = max(tense, key=lambda key: profile.get(key, 0.0))
    return best if profile.get(best, 0.0) > 0 else "none"


def features(
    source: str, candidate: str, *, model: dict[str, Any] | None = None
) -> dict[str, float]:
    """Pairwise features describing the candidate relative to its source."""
    src = tokenize(source)
    cand = tokenize(candidate)
    n_src = max(len(src), 1)
    n_cand = max(len(cand), 1)
    data = model if model is not None else _model()
    lm_src = lm_logprob(source, data)
    lm_cand = lm_logprob(candidate, data)
    pattern_src = _pattern_count(source)
    pattern_cand = _pattern_count(candidate)
    ratio = n_cand / n_src
    tense_src = tense_profile(source)
    tense_cand = tense_profile(candidate)
    return {
        "lm_delta": round(lm_cand - lm_src, 4),
        "lm_mean": round(lm_cand, 4),
        "pattern_delta": float(pattern_src - pattern_cand),
        "pattern_count": float(pattern_cand),
        "length_window": 1.0 if 0.8 <= ratio <= 1.2 else 0.0,
        "length_delta": round(ratio - 1.0, 4),
        "duplicate_rate": round(_duplicate_rate(cand), 4),
        "type_token_ratio": round(len(set(cand)) / n_cand, 4),
        "function_word_ratio": round(
            sum(1 for word in cand if word in _FUNCTION_WORDS) / n_cand, 4
        ),
        "avg_word_len": round(sum(len(word) for word in cand) / n_cand, 3),
        "tense_delta": round(
            sum(abs(tense_cand[key] - tense_src[key]) for key in tense_cand), 4
        ),
        "tense_match": 1.0 if _tense_dominant(tense_cand) == _tense_dominant(tense_src) else 0.0,
    }


def _logit(raw: dict[str, float], classifier: dict[str, Any]) -> float:
    names = list(classifier.get("features") or [])
    weights = list(classifier.get("weights") or [])
    means = list(classifier.get("mean") or [])
    stds = list(classifier.get("std") or [])
    bias = float(classifier.get("bias", 0.0))
    total = bias
    for index, name in enumerate(names):
        value = float(raw.get(name, 0.0))
        mean = float(means[index]) if index < len(means) else 0.0
        std = float(stds[index]) if index < len(stds) else 1.0
        z = (value - mean) / (std if std > 1e-9 else 1.0)
        total += float(weights[index]) * z
    return total


def score_delta(source: str, candidate: str) -> float:
    """ML preference for candidate over the unchanged source (logit scale).

    Zero when the model is missing or the candidate is the unchanged source.
    Positive means the model considers the candidate more natural/less
    AI-patterned than the source; negative means worse.
    """
    data = _model()
    if data is None or candidate == source:
        return 0.0
    classifier = data.get("classifier") or {}
    logit_cand = _logit(features(source, candidate), classifier)
    logit_src = _logit(features(source, source), classifier)
    return round(logit_cand - logit_src, 5)


def naturalness(source: str, candidate: str) -> float:
    """Probability-like naturalness score in [0, 1] from the logistic model."""
    data = _model()
    if data is None:
        return 0.0
    logit = _logit(features(source, candidate), data.get("classifier") or {})
    try:
        return round(1.0 / (1.0 + math.exp(-max(-40.0, min(40.0, logit)))), 5)
    except OverflowError:
        return 0.0 if logit < 0 else 1.0


def score_document(source: str, candidate: str) -> float:
    """Document-level ML preference used to compare whole-document variants.

    LM and pattern features are length-normalized or single counts, so the same
    classifier applies to a paragraph or a whole document.
    """
    return score_delta(source, candidate)
