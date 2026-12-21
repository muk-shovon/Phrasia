"""Meaning guard without a model.

Numbers, names, negations, hedges, quantifiers, technical terms and locked
keywords must be preserved or replaced only by whitelisted equivalents. Every
original content word is kept, mapped, or removed only if on the filler
whitelist. No new facts/opinions. Grammar sanity. Never changes grammatical voice.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from backend.engine import morphology, validators
from backend.engine.lexicon import HEDGES, NEGATIONS

_WORD = re.compile(r"[a-z][a-z']+")
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
_FILLER = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "but", "by",
    "for", "from", "had", "has", "have", "in", "into", "is", "it", "its", "of",
    "on", "or", "that", "the", "their", "them", "then", "there", "these", "which", "who", "whom", "whose",
    "this", "to", "was", "were", "will", "with", "which", "who", "whom", "whose", "that", "however", "moreover",
    "furthermore", "additionally", "overall", "ultimately", "indeed",
    "fundamentally", "essentially", "basically", "actually", "really", "very",
    "quite", "just", "also", "then", "thus", "hence", "plus",
    "because", "since", "although", "though", "while", "when", "where",
    "if", "unless", "until", "before", "after",
    "they", "he", "she", "we", "you", "i",
}
_STOP = _FILLER | {"not", "no", "never", "none", "may", "might", "could", "can", "should", "must", "often", "usually", "sometimes", "perhaps", "probably"}
_QUANTIFIERS = {"all", "always", "any", "both", "each", "every", "few", "many", "much", "never", "none", "often", "several", "some", "usually", "various", "very"}


@lru_cache(maxsize=1)
def _equivalence() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    data_dir = Path(__file__).resolve().parent / "data"
    for name in ("words.json",):
        try:
            rows = json.loads((data_dir / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rows = []
        for row in rows:
            word = str(row.get("word", "")).lower()
            replacement = str(row.get("replacement", "")).lower()
            if not word or not replacement:
                continue
            out.setdefault(word, set()).add(replacement)
            out.setdefault(replacement, set()).add(word)
    # built-in equivalences
    pairs = [
        ("use", "utilize"), ("use", "leverage"), ("use", "utilise"),
        ("is", "serves as"), ("is", "stands as"), ("is", "functions as"),
        ("has", "boasts"), ("has", "features"), ("has", "offers"), ("has", "maintains"),
        ("is", "was"), ("was", "were"), ("is", "are"), ("was", "were"),  # tense preserved separately
        ("to", "in order to"), ("to", "for"),
        ("short", "brief"), ("clear", "plain"),
    ]
    for a, b in pairs:
        out.setdefault(a, set()).add(b); out.setdefault(b, set()).add(a)
    return out


def _tokens(text: str) -> list[str]:
    return _WORD.findall((text or "").lower())


def _content(text: str) -> list[str]:
    return [t for t in _tokens(text) if t not in _STOP]


_ABBREV = {"mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "rev", "messrs"}


def _opens_sentence(prefix: str) -> bool:
    """True when the prefix ends a sentence, not just an abbreviation."""
    if not prefix:
        return True
    if prefix.endswith(("!", "?", "\n")):
        return True
    if not prefix.endswith("."):
        return False
    before = re.search(r"([A-Za-z]+)\.$", prefix)
    return not (before and before.group(1).lower() in _ABBREV)


def _names(text: str) -> set[str]:
    # Sentence-initial function words are not proper names. Without this stop
    # list, prefixing a safe connector to "The tool ..." would look like losing
    # the "name" The. A word seen only at sentence starts is ordinary casing,
    # not evidence of a proper name.
    text = text or ""
    names: set[str] = set()
    for match in re.finditer(r"\b[A-Z][a-zA-Z]+\b", text):
        word = match.group(0)
        if word in validators._NAME_STOP:
            continue
        prefix = text[:match.start()].rstrip()
        # A word that ever appears inside a sentence is a real name, even if
        # it also opens another sentence ("ED Sir ... ED Sir gave ...").
        if not _opens_sentence(prefix):
            names.add(word)
    return names


def _numbers(text: str) -> list[str]:
    return _NUMBER.findall(text or "")


def _set_match(source_word: str, candidate_tokens: set[str]) -> bool:
    if source_word in candidate_tokens:
        return True
    family = morphology.family(source_word)
    if family & candidate_tokens:
        return True
    equivalents = _equivalence().get(source_word, set())
    return bool(equivalents & candidate_tokens)


def preserve_critical(source: str, candidate: str) -> bool:
    src_num = _numbers(source)
    cand_num = _numbers(candidate)
    if src_num != cand_num:
        return False
    if {n.lower() for n in _names(source)} - {n.lower() for n in _names(candidate)}:
        return False
    src_low = _tokens(source); cand_low = set(_tokens(candidate))
    for word in NEGATIONS | HEDGES:
        if src_low.count(word) != _tokens(candidate).count(word):
            # allow whitelisted equivalents for a few hedges? keep strict
            if word in src_low and not _set_match(word, cand_low):
                return False
    for word in _QUANTIFIERS:
        if src_low.count(word) != _tokens(candidate).count(word):
            return False
    return True


def content_coverage(source: str, candidate: str) -> bool:
    cand_tokens = set(_tokens(candidate))
    for word in _content(source):
        if word in _FILLER:
            continue
        if _set_match(word, cand_tokens):
            continue
        # removed only if on filler whitelist
        if word in _FILLER:
            continue
        return False
    return True


def no_new_facts(source: str, candidate: str) -> bool:
    src_tokens = set(_tokens(source))
    src_tokens |= _equivalence_sets(src_tokens)
    for word in _content(candidate):
        if word in _FILLER:
            continue
        if word in src_tokens:
            continue
        if word in _equivalence_sets(src_tokens):
            continue
        # allow contractions and common safe forms
        if word.rstrip("'s") in src_tokens or word + "s" in src_tokens or word.rstrip("s") in src_tokens:
            continue
        return False
    return True


def _equivalence_sets(words: set[str]) -> set[str]:
    out = set(words)
    for word in list(words):
        out |= morphology.family(word)
        out |= _equivalence().get(word, set())
    return out


def locked_preserved(source: str, candidate: str, locked_keywords: list[str]) -> bool:
    src = (source or "").lower(); cand = (candidate or "").lower()
    return all(kw.lower() in cand or kw.lower() not in src for kw in locked_keywords if kw)


def check(
    source: str,
    candidate: str,
    *,
    locked_keywords: list[str] | None = None,
    length_min: float = 0.75,
    length_max: float = 1.4,
    content_min: float = 0.55,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if not preserve_critical(source, candidate):
        reasons.append("critical")
    if not content_coverage(source, candidate):
        reasons.append("content")
    if not no_new_facts(source, candidate):
        reasons.append("new_fact")
    if not locked_preserved(source, candidate, locked_keywords or []):
        reasons.append("locked")
    if not validators.preserve_voice(source, candidate):
        reasons.append("voice")
    if not validators.grammar_sanity(candidate):
        reasons.append("grammar")
    ratio = validators.length_ratio(source, candidate)
    if ratio < length_min or ratio > length_max:
        reasons.append("length")
    ok, extra = validators.validate(
        source, candidate, length_min=length_min, length_max=length_max, content_min=content_min
    )
    reasons.extend(extra)
    return (not reasons and ok), list(dict.fromkeys(reasons))
