"""Fluency metrics: grammar errors, readability and a fixed reference LM.

The reference LM is the small unigram model shipped in
``backend/engine/assets/word_frequency.json``. It is deliberately simple and
fixed, so a rewrite cannot improve its score by changing the corpus. It is a
diagnostic delta, not a claim about any external detector.
"""

from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.engine import sentences, validators

_ROOT = Path(__file__).resolve().parents[1]
_FREQUENCY_PATH = _ROOT / "backend" / "engine" / "assets" / "word_frequency.json"
_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
_VOWELS = re.compile(r"[aeiouy]+")


@lru_cache(maxsize=1)
def _frequency() -> tuple[dict[str, int], int, int]:
    data = json.loads(_FREQUENCY_PATH.read_text(encoding="utf-8"))
    counts = {str(word).lower(): int(count) for word, count in data.items()}
    total = sum(counts.values())
    return counts, total, len(counts)


def _syllables(word: str) -> int:
    value = re.sub(r"[^a-z]", "", word.lower())
    if not value:
        return 0
    if len(value) <= 3:
        return 1
    groups = len(_VOWELS.findall(value))
    if value.endswith("e") and not value.endswith(("le", "ye")) and groups > 1:
        groups -= 1
    return max(1, groups)


def readability(text: str) -> dict[str, Any]:
    words = _WORD.findall(text or "")
    units = sentences.texts(text or "")
    if not words:
        return {
            "words": 0,
            "sentences": 0,
            "syllables": 0,
            "flesch_reading_ease": None,
            "flesch_kincaid_grade": None,
        }
    syllables = sum(_syllables(word) for word in words)
    sentence_count = max(len(units), 1)
    words_per_sentence = len(words) / sentence_count
    syllables_per_word = syllables / len(words)
    ease = 206.835 - 1.015 * words_per_sentence - 84.6 * syllables_per_word
    grade = 0.39 * words_per_sentence + 11.8 * syllables_per_word - 15.59
    return {
        "words": len(words),
        "sentences": len(units),
        "syllables": syllables,
        "flesch_reading_ease": round(ease, 2),
        "flesch_kincaid_grade": round(grade, 2),
    }


def grammar_errors(text: str) -> int:
    return sum(1 for unit in sentences.texts(text or "") if not validators.grammar_sanity(unit))


def perplexity(text: str) -> float | None:
    counts, total, vocabulary = _frequency()
    tokens = [word.lower() for word in _WORD.findall(text or "")]
    if not tokens or not total:
        return None
    denominator = total + vocabulary
    log_sum = 0.0
    for token in tokens:
        probability = (counts.get(token, 0) + 1) / denominator
        log_sum += math.log(probability)
    return round(math.exp(-log_sum / len(tokens)), 3)


def fluency_metrics(source: str, candidate: str) -> dict[str, Any]:
    source_read = readability(source)
    candidate_read = readability(candidate)
    source_errors = grammar_errors(source)
    candidate_errors = grammar_errors(candidate)
    source_ppl = perplexity(source)
    candidate_ppl = perplexity(candidate)
    return {
        "grammar_errors_before": source_errors,
        "grammar_errors_after": candidate_errors,
        "grammar_error_delta": candidate_errors - source_errors,
        "flesch_before": source_read["flesch_reading_ease"],
        "flesch_after": candidate_read["flesch_reading_ease"],
        "readability_delta": (
            round(candidate_read["flesch_reading_ease"] - source_read["flesch_reading_ease"], 2)
            if candidate_read["flesch_reading_ease"] is not None
            and source_read["flesch_reading_ease"] is not None
            else None
        ),
        "grade_before": source_read["flesch_kincaid_grade"],
        "grade_after": candidate_read["flesch_kincaid_grade"],
        "perplexity_before": source_ppl,
        "perplexity_after": candidate_ppl,
        "perplexity_delta": (
            round(candidate_ppl - source_ppl, 3)
            if candidate_ppl is not None and source_ppl is not None
            else None
        ),
    }
