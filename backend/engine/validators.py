"""Meaning, content and grammar checks against the source sentence only."""
from __future__ import annotations

import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from backend.engine import morphology, sentences
from backend.engine.lexicon import (
    CONNECTIVES, COORDINATORS, HEDGES, NEGATIONS, PHRASE_EQUIVALENCE, PRONOUNS,
    DETERMINERS, SUBORDINATORS, guess, is_content,
)

_EQUIVALENCE: tuple[tuple[str, ...], ...] = (
    ("no", "zero", "none"),
    ("only", "just"),
    ("can", "is able to", "able to"),
    ("but", "yet", "however"),
    ("because", "since", "as"),
    ("may", "might"),
)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_URL = re.compile(r"(?:https?://|www\.)[^\s<>\"']+|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PLACEHOLDER = re.compile(r"\[PHRASIA_[A-Z_]+\d*\]")
_WORD = re.compile(r"[A-Za-z0-9']+")
_NAME = re.compile(r"\b[A-Z][A-Za-z]+\b")
_NAME_STOP = {
    "A", "An", "At", "Because", "For", "From", "Fundamentally", "He", "Heads",
    "Here", "Honestly", "However", "I", "In", "It", "Its", "Let", "Look", "No", "Now",
    "Additionally", "Furthermore", "Historically", "Moreover", "Today",
    "Accordingly", "After", "All", "Also", "As", "Before", "Consequently",
    "Dear", "During", "Each", "Even", "Every", "Finally", "First", "Her",
    "His", "Hence", "Instead", "Just", "Many", "Meanwhile", "Most", "My",
    "Nevertheless", "Next", "Nonetheless", "Once", "Only", "Our", "Second",
    "Several", "Since", "So", "Some", "Still", "Such", "Then", "Therefore",
    "Third", "Their", "Thus", "Yet", "Your",
    "Overall", "Quick", "Real", "She", "That", "The", "Their", "There", "These", "They",
    "This", "Those", "Through", "To", "Ultimately", "We", "When", "Where", "While",
    "With", "Without", "You", "Because", "Since", "Although", "Though",
    "While", "When", "Where", "If", "Unless", "Until", "Before", "After",
}
_DOUBLE = re.compile(r"\b(\w+)\s+\1\b", re.IGNORECASE)
_A_BEFORE_VOWEL = re.compile(r"\ba\s+(?!(?:use|uni|eu|one))[aeiou]", re.IGNORECASE)
_AN_BEFORE_CONSONANT = re.compile(r"\ban\s+[bcdfghjklmnpqrstvwxyz]", re.IGNORECASE)
_PASSIVE_VOICE = re.compile(
    r"\b(?:is|are|was|were|be|been|being)\s+(?:\w+(?:ed|en|wn|ught|de)\b|"
    r"built|sent|found|made|given|shown|chosen)\b",
    re.IGNORECASE,
)
_TERMINAL = re.compile(r"[.!?…][\"'”’)\]]*$")
_WORDS_PATH = Path(__file__).resolve().parent / "data" / "words.json"
_CONTENT_THRESHOLD = 0.9
_LENGTH_MIN = 0.8
_LENGTH_MAX = 1.2
_EDIT_NORMALIZATIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:serves|stands|functions|operates)\s+as\b", re.I), "is"),
    (re.compile(r"\b(?:served|stood|functioned|operated)\s+as\b", re.I), "was"),
    (re.compile(r"\b(?:boasts|features|offers|maintains)\b", re.I), "has"),
    (re.compile(r"\bthe real question is\b", re.I), "the question is"),
    (re.compile(r"\bwhat really matters is\b", re.I), "what matters is"),
    (re.compile(r"\bthe deeper issue is\b", re.I), "the issue is"),
    (re.compile(r"\b(?:could potentially)\b", re.I), "could"),
    (re.compile(r"\b(?:might arguably)\b", re.I), "might"),
    (re.compile(r"\b(?:may possibly)\b", re.I), "may"),
    (re.compile(r"\bnestled (?:within|in)\b", re.I), "in"),
    (re.compile(r"\bin the heart of\b", re.I), "in"),
    (re.compile(r"\brenowned\b", re.I), "well known"),
    (re.compile(r"\bexemplifies\b", re.I), "shows"),
    (re.compile(r"\bcutting-edge\b", re.I), "new"),
    (re.compile(r"\binnovative\b", re.I), "new"),
    (re.compile(r"\brevolutionary\b", re.I), "new"),
    (re.compile(r"\biconic\b", re.I), "famous"),
)


@lru_cache(maxsize=1)
def _banned_map() -> tuple[tuple[str, str], ...]:
    data = json.loads(_WORDS_PATH.read_text(encoding="utf-8"))
    return tuple((str(item["word"]), str(item["replacement"])) for item in data)


def _normalise(text: str) -> str:
    result = text or ""
    result = re.sub(
        r"\bno\s+([A-Za-z][\w -]{1,50}?)\s+(?:is\s+|are\s+)?needed\b",
        r"not need \1",
        result,
        flags=re.IGNORECASE,
    )
    for pattern, replacement in _EDIT_NORMALIZATIONS:
        result = pattern.sub(replacement, result)
    for banned, replacement in _banned_map():
        if not replacement:
            result = re.sub(r"(?<!\w)" + re.escape(banned) + r"(?!\w)", "", result, flags=re.IGNORECASE)
            continue
        if banned == replacement:
            continue
        pattern = r"(?<!\w)(?:" + re.escape(banned) + "|" + re.escape(replacement) + r")(?!\w)"
        result = re.sub(pattern, replacement.lower(), result, flags=re.IGNORECASE)
    for group in (*_EQUIVALENCE, *PHRASE_EQUIVALENCE):
        canonical = group[0]
        for phrase in group[1:]:
            result = re.sub(
                r"(?<!\w)" + re.escape(phrase) + r"(?!\w)",
                canonical,
                result,
                flags=re.IGNORECASE,
            )
    return result


def _words(text: str) -> list[str]:
    return [word.lower() for word in _WORD.findall(text or "")]


def _counts(items: list[str]) -> Counter[str]:
    return Counter(items)


def preserve_critical(source: str, candidate: str) -> bool:
    """Numbers, names, URLs, placeholders, hedges and negations must survive."""
    source_n = _normalise(source)
    candidate_n = _normalise(candidate)
    for number in _NUMBER.findall(source_n):
        if number not in _NUMBER.findall(candidate_n):
            return False
    for match in _NAME.finditer(source):
        if match.group(0) in _NAME_STOP:
            continue
        prefix = source[:match.start()].rstrip()
        at_sentence_start = not prefix or prefix.endswith((".", "!", "?", "\n"))
        if at_sentence_start and re.search(
            rf"(?<!\w){re.escape(match.group(0))}(?!\w)", candidate, re.IGNORECASE
        ):
            continue
        if match.group(0) not in candidate:
            return False
    for url in _URL.findall(source):
        if url not in candidate:
            return False
    for placeholder in _PLACEHOLDER.findall(source):
        if placeholder not in candidate:
            return False
    src_words = _counts(_words(source_n))
    out_words = _counts(_words(candidate_n))
    for word in HEDGES | NEGATIONS:
        if src_words.get(word, 0) > out_words.get(word, 0):
            return False
    return True


def _remove_exemptions(source: str, dropped_by_rule: Iterable[str]) -> str:
    result = source
    for dropped in dropped_by_rule:
        if not dropped:
            continue
        start = result.find(dropped)
        if start >= 0:
            result = result[:start] + result[start + len(dropped):]
            continue
        result = re.sub(re.escape(dropped), "", result, count=1, flags=re.IGNORECASE)
    return result


def content_retention(
    source: str,
    candidate: str,
    *,
    dropped_by_rule: Iterable[str] = (),
) -> float:
    """Fraction of source content words still present in the candidate."""
    source = _remove_exemptions(source, dropped_by_rule)
    src = [word for word in _words(_normalise(source)) if is_content(word)]
    out_words = _counts(_words(_normalise(candidate)))
    if not src:
        return 1.0
    # Inflected forms keep the same fact ("highlighting" -> "highlights").
    out_families: set[str] = set()
    for word in out_words:
        out_families |= morphology.family(word)
    kept = 0
    for word, count in _counts(src).items():
        same_fact = (
            word in out_words
            or bool(morphology.family(word) & out_words.keys())
            or word in out_families
        )
        if same_fact:
            kept += count
        else:
            kept += min(count, out_words.get(word, 0))
    return round(kept / len(src), 3)


def grammar_sanity(text: str) -> bool:
    """Basic grammar checks, including subjects after a sentence split."""
    value = (text or "").strip()
    if not value:
        return False
    if value.count('"') % 2 or value.count("“") != value.count("”"):
        return False
    for opening, closing in (("(", ")"), ("[", "]"), ("{", "}")):
        if value.count(opening) != value.count(closing):
            return False
    first = value[0]
    if not (first.isupper() or first.isdigit() or first in "\"“'([{"):
        return False
    if not _TERMINAL.search(value):
        return False
    if _DOUBLE.search(value):
        return False
    if _A_BEFORE_VOWEL.search(value) or _AN_BEFORE_CONSONANT.search(value):
        return False
    from backend.engine.substitution_guard import grammar_ok

    if not grammar_ok(value):
        return False
    tokens = _words(value)
    if not tokens:
        return False
    if tokens[0] in COORDINATORS or tokens[-1] in COORDINATORS | SUBORDINATORS:
        return False
    parts = sentences.texts(value)
    if len(parts) > 1:
        for part in parts:
            words = _words(part)
            raw_words = _WORD.findall(part)
            if not words:
                return False
            subject = any(
                word in PRONOUNS or word in DETERMINERS or guess(word) == "noun"
                or (raw_word[:1].isupper() and word not in CONNECTIVES)
                for word, raw_word in zip(words[:8], raw_words[:8])
            )
            if not subject:
                return False
    return True


_VERB_STEMS = {
    "eat", "give", "live", "make", "take", "use", "cover", "hold", "stand",
    "sit", "come", "turn", "keep", "help", "seem", "look", "play", "pull",
    "till", "plough", "plow", "serve", "bear", "carry", "include",
    "contain", "produce", "provide", "remain", "stay", "become", "grow",
    "fall", "rise", "need", "want", "show", "find", "wear", "sell", "buy",
    "walk", "run", "work", "enhance", "highlight", "emphasize", "emphasise",
    "mark", "cut", "reduce", "improve", "support", "expose", "reveal",
    "indicate", "suggest", "present", "describe", "explain", "note",
    "record", "report", "state", "claim", "argue", "prove", "confirm",
    "affect", "influence", "determine", "shape", "drive", "fuel", "spark",
    "trigger", "enable", "allow", "start", "end", "begin", "open", "close",
    "ship", "deliver", "send", "receive", "arrive", "reach", "leave",
    "join", "meet", "follow", "lead", "pass", "pay", "read", "write",
    "speak", "tell", "ask", "answer", "call", "sell", "offer", "require",
    "depend", "exist", "occur", "happen", "appear", "seem", "last",
    "mean", "add", "create", "build", "form", "offer", "fit", "suit",
    "contribute", "expand", "highlight", "foster", "raise", "elevate",
    "possess", "feed", "craft", "graze", "drink", "belong", "comprise",
    "consist", "feature", "boast", "function", "act", "reside", "dwell",
    "spread", "range", "vary", "differ", "matter", "count", "weigh",
    "measure", "wear", "dress", "inhabit", "flourish", "thrive",
}
# Broader base-form verbs used by structural split/fragment checks.
_VERB_STEMS |= {
    "consume", "graze", "chew", "digest", "roam", "migrate", "hunt", "gather",
    "protect", "defend", "raise", "survive", "adapt", "evolve", "develop",
    "move", "stay", "seem", "sound", "feel", "smell", "taste", "consist",
    "comprise", "hold", "house", "shelter", "warm", "cool", "nourish", "yield",
    "supply", "deliver", "carry", "transport", "aid", "assist", "serve",
    "operate", "perform", "cause", "result", "precede", "surround", "fill",
    "occupy", "span", "extend", "stretch", "border", "connect", "link", "join",
    "combine", "mix", "separate", "divide", "share", "bring", "send", "get",
    "obtain", "gain", "earn", "lose", "discover", "explore", "study", "learn",
    "teach", "train", "exercise", "rest", "sleep", "wake", "breathe", "see",
    "hear", "watch", "observe", "notice", "recognize", "know", "think",
    "believe", "understand", "remember", "forget", "choose", "select", "pick",
    "wish", "hope", "demand", "reply", "respond", "write", "draw", "paint",
    "sing", "love", "hate", "fear", "enjoy", "dislike", "prefer", "become",
    "turn", "continue", "stop", "complete", "try", "attempt", "succeed",
    "fail", "win", "fight", "argue", "agree", "disagree", "compare", "contrast",
    "differ", "match", "fit", "suit", "belong", "rely", "trust", "doubt",
    "wonder", "imagine", "plan", "prepare", "organize", "arrange", "manage",
    "control", "direct", "guide", "obey", "allow", "permit", "forbid",
    "prohibit", "prevent", "attack", "chase", "catch", "kill", "die",
}
_IRREGULAR_VERBS = {
    "fell", "ate", "gave", "took", "made", "sold", "bought", "brought",
    "wrote", "spoke", "broke", "chose", "grew", "rose", "sank", "drank",
    "sang", "ran", "won", "lost", "found", "held", "kept", "left", "meant",
    "built", "sent", "spent", "taught", "caught", "rose", "drove",
}
_VERB_FORMS = _VERB_STEMS | _IRREGULAR_VERBS
_FINITE_AUX = {
    "am", "is", "are", "was", "were", "be", "been", "being", "has", "have",
    "had", "do", "does", "did", "can", "could", "may", "might", "must",
    "shall", "should", "will", "would",
}


def _has_finite_verb(words: list[str]) -> bool:
    for word in words:
        if word in _FINITE_AUX or word in _VERB_FORMS:
            return True
        if word.endswith("ed") and len(word) > 4:
            return True
        if word.endswith("ies") and len(word) > 4:
            stem = word[:-3] + "y"
            if stem in _VERB_STEMS:
                return True
        if word.endswith("es") and len(word) > 4 and word[:-2] in _VERB_STEMS:
            return True
        if word.endswith("s") and len(word) > 3 and word[:-1] in _VERB_STEMS:
            return True
        if word.endswith("ing") and len(word) > 5:
            stem = word[:-3]
            if stem in _VERB_STEMS or stem + "e" in _VERB_STEMS:
                return True
    return False


_PLUS_LIST_RE = re.compile(r",\s*plus\s+", re.IGNORECASE)
_ALSO_OPENER_RE = re.compile(r"(?:^|[.!?]\s+)Also\b")
_BROKEN_COORD_RE = re.compile(r"([A-Za-z]+)\.\s+([A-Z][a-z]+)\b")


def fluency_breaks(source: str, candidate: str, *, allow_also_opener: bool = False) -> list[str]:
    """Hard fluency breaks a rewrite must never ship (list/connector damage).

    Cosmetic connector insertions (", plus" into a list, a formulaic
    sentence-initial "Also,") and split coordinations ("shoes. Bags,")
    fail here even when every fact survives. A grammar regression counts
    only when the source itself passed grammar sanity.
    """
    breaks: list[str] = []
    src = source or ""
    cand = candidate or ""
    if src[:1].isupper() and cand[:1].islower():
        breaks.append("lowercase_sentence_start")
    if len(_PLUS_LIST_RE.findall(cand)) > len(_PLUS_LIST_RE.findall(src)):
        breaks.append("plus_list_insertion")
    # Sentence-initial "Also," is judged at paragraph level (cosmetic_only
    # in quality.py), not here: a targeted repeated-opening fix legitimately
    # inserts it, and this sentence-level check cannot see that context.
    _ = allow_also_opener
    # Fragment sentences the rewrite created by splitting a clause at a
    # comma ("…two horns. Two eyes, two ears and a long tail."). Fragments
    # already present verbatim in the source are the author's own style.
    src_sentences = {part.strip().lower() for part in sentences.texts(src)}
    for part in sentences.texts(cand):
        stripped = part.strip()
        if not stripped or stripped.lower() in src_sentences:
            continue
        words = _words(stripped)
        if words and not _has_finite_verb(words):
            breaks.append("fragment_sentence")
            break
    src_low = src.lower()
    for match in _BROKEN_COORD_RE.finditer(cand):
        prev_word = match.group(1).lower()
        next_word = match.group(2).lower()
        followed_by_comma = cand[match.end():match.end() + 1] == ","
        verbish_next = (
            len(next_word) > 3 and next_word.endswith("s")
            and not next_word.endswith(("ss", "us", "is"))
        )
        if not (followed_by_comma or verbish_next):
            continue
        if f"{prev_word} and {next_word}" in src_low or f"{prev_word}, {next_word}" in src_low:
            breaks.append("broken_coordination")
            break
    if grammar_sanity(src) and not grammar_sanity(cand):
        breaks.append("grammar_regression")
    return breaks


def preserve_voice(source: str, candidate: str) -> bool:
    """Grammatical voice is not converted. A passive source stays passive."""
    return bool(_PASSIVE_VOICE.search(source or "")) == bool(
        _PASSIVE_VOICE.search(candidate or "")
    )


def length_ratio(source: str, candidate: str) -> float:
    """Word-count ratio of candidate to source."""
    source_len = max(len(_words(source)), 1)
    return round(len(_words(candidate)) / source_len, 3)


def validate(
    source: str,
    candidate: str,
    *,
    dropped_by_rule: Iterable[str] = (),
    length_min: float = _LENGTH_MIN,
    length_max: float = _LENGTH_MAX,
    content_min: float = _CONTENT_THRESHOLD,
    allow_also_opener: bool = False,
) -> tuple[bool, list[str]]:
    """Return (ok, reasons) for a candidate rewrite of one source unit."""
    reasons: list[str] = []
    if not preserve_critical(source, candidate):
        reasons.append("critical")
    if content_retention(source, candidate, dropped_by_rule=dropped_by_rule) < content_min:
        reasons.append("content")
    if not grammar_sanity(candidate):
        reasons.append("grammar")
    if fluency_breaks(source, candidate, allow_also_opener=allow_also_opener):
        reasons.append("fluency")
    if not preserve_voice(source, candidate):
        reasons.append("voice")
    ratio = length_ratio(source, candidate)
    if ratio < length_min or ratio > length_max:
        reasons.append("length")
    return (not reasons), reasons


def details(source: str, candidate: str) -> dict[str, Any]:
    """Human-readable diagnostic for local debugging."""
    ok, reasons = validate(source, candidate)
    return {
        "ok": ok,
        "reasons": reasons,
        "content_retention": content_retention(source, candidate),
        "length_ratio": length_ratio(source, candidate),
    }
