"""Candidate quality signals and ordered ranking (Phase 5).

Hard validation (facts, protected spans, anchors, length) stays in
``backend.core.ai`` and always runs before this module. Here we score the
candidates that already passed it, and rank them with a ladder where
meaning and naturalness dominate the AI-pattern signal. The local proxy
score is a writing-pattern signal only; it is never a detector score.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import asdict, dataclass
from statistics import pstdev
from typing import Iterable

from backend.core import fact_ledger
from backend.engine import proxy, sentences, validators
from backend.engine.lexicon import guess
from backend.engine.skill import scan as skill_scan

_SCAN_OPTIONS = {"replace_dashes": True, "straight_quotes": True}
_WORD = re.compile(r"[A-Za-z][A-Za-z']+")

# How much rewriting each strength/intent should aim for. Used only for the
# change-ratio fit signal, never to reject a candidate.
_STRENGTH_TARGET = {"light": 0.25, "standard": 0.45, "deep": 0.60}
_INTENT_TARGET = {"conservative": 0.22, "natural": 0.45, "concise": 0.40}
_INTENT_LENGTH = {"conservative": 1.0, "natural": 1.0, "concise": 0.85}

_CONTRACTION_RE = re.compile(r"\b\w+'(?:t|s|re|ve|ll|d|m)\b", re.I)
_FORMAL_WORDS = {
    "commence", "commenced", "utilize", "utilise", "utilized", "endeavour",
    "endeavor", "subsequently", "regarding", "pursuant", "hereby", "thereof",
    "aforementioned", "facilitate", "facilitates", "demonstrate", "approximately",
    "obtain", "assist", "prior", "subsequent", "numerous", "individuals",
}
_INFORMAL_WORDS = {
    "gonna", "wanna", "kinda", "stuff", "awesome", "cool", "okay", "totally",
    "super", "folks", "huge", "lots", "hey", "yep", "nope",
}
_INTENSIFIERS = {
    "very", "really", "quite", "extremely", "incredibly", "highly",
    "significantly", "remarkably", "undoubtedly", "clearly",
}
_WORDY_PHRASES = (
    "in order to", "due to the fact that", "at this point in time",
    "for the purpose of", "in the event that", "a number of",
    "the reason why is that", "it is important to note that",
)
_OPINION_PHRASES = ("i think", "i believe", "i feel", "in my opinion")
_CONNECTORS = {
    "additionally", "moreover", "furthermore", "however", "therefore",
    "consequently", "nevertheless", "nonetheless",
}
_EVALUATIVE_WORDS = {
    "significance", "testament", "vibrant", "seamless", "robust",
    "groundbreaking", "renowned", "prestigious", "intricate", "tapestry",
    "landscape", "synergy", "showcase", "nutritious", "assorted",
    "processed", "domesticated", "notable", "primarily",
}
_APPOSITIVES_RE = re.compile(r",\s+(?:a|an|the)\s+[^,]{2,60},")
_PURPOSE_RE = re.compile(r"\bused to\b|\bserves?\s+(?:as|to)\b")


_COSMETIC_WORDS = {
    "also", "plus", "moreover", "furthermore", "additionally", "besides",
    "instead", "serves", "range", "various", "primarily", "mainly",
    "especially", "notably",
}


def cosmetic_only(source: str, candidate: str) -> bool:
    """True when a candidate only swaps words / inserts connectors.

    No sentence-count or word-order structure change, and no pattern-tell
    reduction: the edit makes the text look different without making it
    read better. A tell-fixing synonym swap (utilize -> use) is not
    cosmetic because it reduces the pattern count.
    """
    src_words, cand_words = _words(source), _words(candidate)
    if not src_words or not cand_words or src_words == cand_words:
        return False
    try:
        pattern_reduction = len(skill_scan.scan(source, _SCAN_OPTIONS)) - len(
            skill_scan.scan(candidate, _SCAN_OPTIONS))
    except Exception:
        pattern_reduction = 0
    if pattern_reduction > 0:
        return False
    from collections import Counter

    added = Counter(cand_words) - Counter(src_words)
    removed = Counter(src_words) - Counter(cand_words)
    if len(sentences.texts(source)) != len(sentences.texts(candidate)):
        # Split/merge-only change: same words apart from inserted
        # connectors/pronouns and dropped relative pronouns/intensifiers.
        allowed_added = _COSMETIC_WORDS | {"it", "they", "he", "she", "we", "you", "this", "that"}
        allowed_removed = {"which", "that", "who", "very", "really", "just", "quite", "also", "plus"}
        return (
            set(added) <= allowed_added
            and set(removed) <= allowed_removed
            and sum(added.values()) <= 4
        )
    if not added:
        # Deletion-only edits that remove no tell are cosmetic too (and may
        # be weak deletions of meaning-bearing modifiers). Pure reordering
        # (insert+delete opcodes, e.g. a fronted clause) is structural.
        removed = Counter(src_words) - Counter(cand_words)
        if not (0 < sum(removed.values()) <= 3):
            return False
        matcher = difflib.SequenceMatcher(None, src_words, cand_words, autojunk=False)
        return all(tag in {"equal", "delete"} for tag, *_rest in matcher.get_opcodes())
    if set(added) <= _COSMETIC_WORDS and sum(added.values()) <= 3:
        return True
    # Word-order preserving replacements only (equal/replace opcodes). The
    # threshold stays low: one or two swapped words is a fake change, but a
    # broader rephrasing (several replacements/insertions) is a real one.
    matcher = difflib.SequenceMatcher(None, src_words, cand_words, autojunk=False)
    if all(tag in {"equal", "replace"} for tag, *_rest in matcher.get_opcodes()):
        return change_ratio(source, candidate) < 0.20
    return False


def _unsupported_new_details(source: str, candidate: str) -> bool:
    """Gate-2 detail: embellishment/evaluative words the source never had,
    or wholesale new content (most candidate words are new to the source)."""
    new_words = set(fact_ledger._new_content_words(source, candidate))
    if new_words & _EVALUATIVE_WORDS:
        return True
    ratio = len(new_words) / max(1, len(set(_words(candidate))))
    return ratio > 0.45


@dataclass(frozen=True)
class QualitySignals:
    """Separate quality signals, each 0-100 and higher-is-better.

    ``ai_pattern_score`` and ``over_edit_score`` are inverted signals:
    higher means more AI-style patterns or more over-editing, so ranking
    prefers lower values for them.
    """

    meaning_score: float
    grammar_score: float
    naturalness_score: float
    structure_score: float
    style_fit_score: float
    ai_pattern_score: float
    over_edit_score: float

    def as_dict(self) -> dict[str, float]:
        return {name: round(value, 1) for name, value in asdict(self).items()}


@dataclass(frozen=True)
class RankedCandidate:
    text: str
    provider: str  # "ai" (Groq) or "local" (rule engine)
    signals: QualitySignals
    score: float
    key: tuple


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _words(text: str) -> list[str]:
    return [word.lower() for word in _WORD.findall(text or "")]


def _word_count(text: str) -> int:
    return max(1, len((text or "").split()))


def _sentence_key(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", (text or "").lower()).strip()


def change_ratio(source: str, candidate: str) -> float:
    left = _words(source)
    if not left:
        return 1.0
    return 1.0 - difflib.SequenceMatcher(
        None, left, _words(candidate), autojunk=False
    ).ratio()


def length_ratio(source: str, candidate: str) -> float:
    return _word_count(candidate) / _word_count(source)


def unchanged_count(source: str, candidate: str) -> int:
    """Source sentences that came back word for word."""
    candidate_keys = {
        _sentence_key(part) for part in sentences.texts(candidate)
    }
    kept = 0
    for unit in sentences.texts(source):
        if len(_words(unit)) < 5:
            continue
        if _sentence_key(unit) in candidate_keys:
            kept += 1
    return kept


def _protected(source: str, candidate: str) -> bool:
    src = fact_ledger.build_fact_ledger(source)
    cand = fact_ledger.build_fact_ledger(candidate)
    return src.protected == cand.protected


def _meaning_score(source: str, candidate: str) -> float:
    issues = fact_ledger.validate(source, candidate)
    hard = sum(1 for issue in issues if issue.severity == "hard")
    soft = sum(1 for issue in issues if issue.severity == "soft")
    score = 100.0 - 60.0 * hard - 6.0 * soft
    source_words = set(_words(source))
    if source_words:
        kept = len(source_words & set(_words(candidate))) / len(source_words)
        if kept < 0.35:
            score -= (0.35 - kept) * 100.0
    return _clamp(score)


def _grammar_score(text: str) -> float:
    score = 100.0
    for unit in sentences.texts(text) or ([text] if text else []):
        stripped = unit.strip()
        if not stripped:
            continue
        words = _WORD.findall(stripped)
        if stripped[0].islower() and stripped[0] != "i":
            score -= 8
        if not re.search(r"[.!?…][\"'”’)\]]*$", stripped):
            score -= 6
        if len(words) < 3:
            score -= 4
        if re.search(r"\b(\w+)\s+\1\b", stripped, re.I):
            score -= 6
        if re.search(r"\s+[,.!?;:]", stripped):
            score -= 3
    if text.count('"') % 2:
        score -= 6
    if text.count("(") != text.count(")"):
        score -= 6
    return _clamp(score)


def _cv(lengths: list[int]) -> float:
    if len(lengths) < 2:
        return 0.0
    mean = sum(lengths) / len(lengths)
    return pstdev(lengths) / mean if mean else 0.0


def _commonness(words: list[str]) -> float:
    if not words:
        return 0.0
    frequency = proxy.frequency()
    if not frequency:
        return 0.3
    return sum(1 for word in words if frequency.get(word)) / len(words)


def _naturalness_score(candidate: str) -> float:
    units = sentences.texts(candidate) or ([candidate] if candidate else [])
    if not units:
        return 0.0
    lengths = [len(_words(unit)) for unit in units]
    rhythm = 100.0 if len(lengths) < 2 else _clamp(60.0 + _cv(lengths) * 80.0)
    common = _clamp(55.0 + _commonness(_words(candidate)) * 45.0)
    openers = len({_words(unit)[0] for unit in units if _words(unit)})
    opener = 100.0 * openers / max(len(units), 1)
    words = _words(candidate)
    bigrams = [" ".join(words[i:i + 2]) for i in range(max(len(words) - 1, 0))]
    repeats = sum(1 for bigram in set(bigrams) if bigrams.count(bigram) > 1)
    repeat = _clamp(100.0 - repeats * 8.0)
    return _clamp(
        rhythm * 0.35 + common * 0.30 + opener * 0.20 + repeat * 0.15
    )


def _structure_score(source: str, candidate: str) -> float:
    units = sentences.texts(candidate) or ([candidate] if candidate else [])
    source_units = sentences.texts(source) or ([source] if source else [])
    if not units:
        return 0.0
    lengths = [len(_words(unit)) for unit in units]
    rhythm = 40.0 if len(lengths) < 2 else _clamp(40.0 + _cv(lengths) * 100.0)
    openers = len({_words(unit)[0] for unit in units if _words(unit)})
    opener = 100.0 * openers / max(len(units), 1)
    delta = abs(len(units) - len(source_units))
    delta_score = 100.0 if delta <= 2 else max(0.0, 100.0 - (delta - 2) * 20.0)
    return _clamp(
        rhythm * 0.40 + opener * 0.30 + delta_score * 0.30
    )


def _style_fit_score(
    text: str, *, purpose: str = "general", register: str = "neutral"
) -> float:
    lower = (text or "").lower()
    words = _words(text)
    score = 100.0
    contractions = len(_CONTRACTION_RE.findall(lower))
    formal = sum(1 for word in words if word in _FORMAL_WORDS)
    informal = sum(1 for word in words if word in _INFORMAL_WORDS)
    if register == "formal":
        score -= min(45.0, contractions * 12.0)
        score -= min(24.0, informal * 8.0)
    elif register in {"conversational", "friendly", "warm"}:
        score -= min(30.0, formal * 8.0)
        if register in {"friendly", "warm"} and contractions == 0 and len(words) >= 12:
            score -= 4.0
    if register in {"concise", "direct"}:
        wordy = sum(lower.count(phrase) for phrase in _WORDY_PHRASES)
        score -= min(30.0, wordy * 10.0)
        score -= min(18.0, sum(1 for unit in sentences.texts(text) if len(_words(unit)) > 28) * 6.0)
    if purpose in {"academic", "technical"}:
        opinions = sum(lower.count(phrase) for phrase in _OPINION_PHRASES)
        score -= min(30.0, opinions * 15.0)
        score -= min(12.0, sum(1 for word in words if word in _INTENSIFIERS) * 4.0)
        score -= min(18.0, contractions * 6.0)
    return _clamp(score)


def _ai_pattern_score(text: str) -> float:
    words = max(len(_words(text)), 1)
    try:
        tells = skill_scan.scan(text or "", _SCAN_OPTIONS)
    except Exception:
        tells = []
    return _clamp(len(tells) * 100.0 / words * 12.0)


def _target_change(strength: str = "standard", intent: str | None = None) -> float:
    if intent in _INTENT_TARGET:
        return _INTENT_TARGET[intent]
    return _STRENGTH_TARGET.get(strength, 0.45)


def _target_length(intent: str | None = None) -> float:
    return _INTENT_LENGTH.get(intent or "", 1.0)


def _over_edit_score(
    source: str,
    candidate: str,
    *,
    strength: str = "standard",
    intent: str | None = None,
) -> float:
    target_change = _target_change(strength, intent)
    target_length = _target_length(intent)
    over = max(0.0, change_ratio(source, candidate) - (target_change + 0.15)) * 260.0
    over += max(
        0.0, abs(length_ratio(source, candidate) - target_length) - 0.15
    ) * 200.0
    # Synonym cycling shows up as candidate content words that appear
    # nowhere in the source (no family/equivalence match). A natural edit
    # needs few of them; wholesale rewording needs many.
    new_words = fact_ledger._new_content_words(source, candidate)
    new_ratio = len(new_words) / max(1, len(set(_words(candidate))))
    over += max(0.0, new_ratio - 0.25) * 220.0
    # Unsupported evaluative/purposeful additions and showy upgrades.
    over += len(set(new_words) & _EVALUATIVE_WORDS) * 10.0
    extra_purpose = len(_PURPOSE_RE.findall(candidate.lower())) - len(
        _PURPOSE_RE.findall(source.lower()))
    over += max(0, extra_purpose) * 8.0
    # New adjectives/adverbs the source never had.
    added_modifiers = [w for w in new_words if guess(w) in {"adjective", "adverb"}]
    over += len(added_modifiers) * 3.0
    # Unnecessary appositive insertions (candidate has more than source).
    extra_appositives = len(_APPOSITIVES_RE.findall(candidate)) - len(
        _APPOSITIVES_RE.findall(source))
    over += max(0, extra_appositives) * 8.0
    # Repeated connector tissue beyond the source's own connectors.
    src_words, cand_words = _words(source), _words(candidate)
    extra_connectors = sum(
        max(0, cand_words.count(w) - src_words.count(w)) for w in _CONNECTORS
    )
    over += extra_connectors * 6.0
    # Unusual vocabulary where ordinary source vocabulary would work:
    # candidate words that are neither in the source nor common words.
    frequency = proxy.frequency()
    source_set = set(src_words)
    unusual = [
        word for word in set(cand_words)
        if word not in source_set and not frequency.get(word)
    ]
    unusual_ratio = len(unusual) / max(1, len(set(cand_words)))
    over += max(0.0, unusual_ratio - 0.15) * 150.0
    # Unnecessary sentence splits/merges beyond a one-sentence change.
    delta = abs(len(sentences.texts(candidate)) - len(sentences.texts(source)))
    over += max(0, delta - 1) * 3.0
    return _clamp(over)


def signals(
    source: str,
    candidate: str,
    *,
    purpose: str = "general",
    register: str = "neutral",
    strength: str = "standard",
    intent: str | None = None,
) -> QualitySignals:
    """Quality signals for a candidate that already passed hard validation."""
    return QualitySignals(
        meaning_score=_meaning_score(source, candidate),
        grammar_score=_grammar_score(candidate),
        naturalness_score=_naturalness_score(candidate),
        structure_score=_structure_score(source, candidate),
        style_fit_score=_style_fit_score(candidate, purpose=purpose, register=register),
        ai_pattern_score=_ai_pattern_score(candidate),
        over_edit_score=_over_edit_score(
            source, candidate, strength=strength, intent=intent
        ),
    )


def signals_dict(
    source: str,
    candidate: str,
    *,
    purpose: str = "general",
    register: str = "neutral",
    strength: str = "standard",
    intent: str | None = None,
) -> dict[str, float]:
    return signals(
        source,
        candidate,
        purpose=purpose,
        register=register,
        strength=strength,
        intent=intent,
    ).as_dict()


def composite_score(signals: QualitySignals) -> float:
    """Composite 0-100 after hard validation.

    Meaning (0.30) and naturalness (0.26) dominate, so a candidate cannot
    win on a lower AI-pattern score alone: the AI-pattern term is only
    0.06 of the composite, and over-editing (0.08) outweighs it.
    """
    return round(
        signals.meaning_score * 0.30
        + signals.naturalness_score * 0.26
        + signals.grammar_score * 0.16
        + signals.structure_score * 0.06
        + signals.style_fit_score * 0.08
        + (100.0 - signals.ai_pattern_score) * 0.06
        + (100.0 - signals.over_edit_score) * 0.08,
        3,
    )


def _soft_warning_count(source: str, candidate: str) -> int:
    count = 0
    for issue in fact_ledger.validate(source, candidate):
        if issue.severity != "soft":
            continue
        count += 2 if issue.code in {"changed_modal", "hedge_change"} else 1
    return count


def rank_key(
    source: str,
    candidate: str,
    provider: str,
    signals_value: QualitySignals,
    *,
    strength: str = "standard",
    intent: str | None = None,
) -> tuple:
    """Ordered ladder. Lower is better.

    1. Protected spans (hard validation runs before ranking).
    2. Unsupported new details (embellishment/evaluative additions).
    3. Meaning-safe, then grammar, naturalness, and context fit.
    4. Moderate structural improvement (change near the strength target).
    5. Minimal unnecessary word changes (over-edit ascending).
    6. AI-pattern score only as a supporting signal.
    Provider, length fit, and soft warnings break remaining ties
    deterministically, ending with the candidate text. A copied sentence
    keeps its strict-gate penalty right after the protected gate.
    """
    return (
        0 if _protected(source, candidate) else 1,
        1 if unchanged_count(source, candidate) else 0,
        1 if validators.fluency_breaks(source, candidate) else 0,
        1 if _unsupported_new_details(source, candidate) else 0,
        1 if cosmetic_only(source, candidate) else 0,
        -round(signals_value.meaning_score, 1),
        -round(signals_value.grammar_score, 1),
        -round(signals_value.naturalness_score, 1),
        -round(signals_value.style_fit_score, 1),
        round(abs(change_ratio(source, candidate) - _target_change(strength, intent)), 3),
        round(signals_value.over_edit_score, 1),
        round(signals_value.ai_pattern_score, 1),
        0 if provider == "ai" else 1,
        round(abs(length_ratio(source, candidate) - _target_length(intent)), 3),
        _soft_warning_count(source, candidate),
        unchanged_count(source, candidate),
        (candidate or "").strip(),
    )


def rank(
    source: str,
    candidates: Iterable[tuple[str, str]],
    *,
    strength: str = "standard",
    purpose: str = "general",
    register: str = "neutral",
    intent: str | None = None,
) -> list[RankedCandidate]:
    """Rank valid candidates (best first). Duplicates are collapsed."""
    seen: set[str] = set()
    ranked: list[RankedCandidate] = []
    for text, provider in candidates:
        candidate = (text or "").strip()
        if not candidate:
            continue
        key = _sentence_key(candidate)
        if key in seen:
            continue
        seen.add(key)
        value = signals(
            source,
            candidate,
            purpose=purpose,
            register=register,
            strength=strength,
            intent=intent,
        )
        ranked.append(RankedCandidate(
            text=candidate,
            provider=provider,
            signals=value,
            score=composite_score(value),
            key=rank_key(
                source, candidate, provider, value,
                strength=strength, intent=intent,
            ),
        ))
    ranked.sort(key=lambda item: item.key)
    return ranked
