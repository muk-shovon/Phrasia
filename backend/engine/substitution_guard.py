"""Substitution safety. Every replacement needs a grammatical frame precondition."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
ASSETS = Path(__file__).resolve().parent / "assets"

# Words in these frames cannot take adjective substitutes.
_PREDICATIVE_TO_VERB = re.compile(
    r"\b(?:main|key|important|essential|vital|crucial)\s+to\s+"
    r"(?:note|know|consider|remember|emphasize|highlight|mention|observe|state|say|see|understand|recognize)\b",
    re.IGNORECASE,
)
_ADJ_TO_VERB = re.compile(
    r"\b(?:main|key|important|essential|vital|crucial|effective|indispensable)\s+to\s+\w+",
    re.IGNORECASE,
)
# `is key.` / `is main.` are not predicative adjectives for the grammar gate,
# but `key to <noun>` ("Cows are key to humans") is a valid frame.
_BAD_PREDICATIVE = re.compile(
    r"\b(?:is|are|was|were|seems|appears)\s+(?:main|key)\s*(?=[.,;!?]|$)",
    re.IGNORECASE,
)
_A_BEFORE_VOWEL = re.compile(r"\ba\s+(?!(?:use|uni|eu|one))[aeiou]", re.IGNORECASE)
_AN_BEFORE_CONSONANT = re.compile(r"\ban\s+[bcdfghjklmnpqrstvwxyz]", re.IGNORECASE)
_BAD_COLLOCATIONS = {
    "a main", "a key", "an main", "an key", "main to note", "key to note",
    "is main", "is key", "was main", "was key", "needed and valuable",
    "main to note that", "key to note that", "a notable resources",
}
_WORD = re.compile(r"[a-z][a-z']+")


@lru_cache(maxsize=1)
def common_bigrams() -> set[str]:
    for path in (ASSETS / "common_bigrams.json", DATA / "common_bigrams.json"):
        if path.is_file():
            try:
                return set(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                return set()
    return set()


def frame_ok(entry: dict, source_word: str, before: str, after: str) -> bool:
    """Return whether `replacement` is valid in this grammatical frame."""
    if int(entry.get("risk", 1)) >= 2:
        return False
    frame = str(entry.get("frame_precondition", entry.get("guard", "") or ""))
    if isinstance(entry.get("guard"), list):
        guard = {str(g).lower() for g in entry["guard"]}
        nearby = set(re.findall(r"[a-z]+", before.lower() + " " + after.lower()))
        if guard & nearby:
            return False
    pos = str(entry.get("pos", entry.get("part_of_speech", ""))).lower()
    prev = re.findall(r"[a-z]+", before.lower())
    nxt = re.findall(r"[a-z]+", after.lower())
    p = prev[-1] if prev else ""
    n = nxt[0] if nxt else ""

    # `important to note` / `key to note` have no safe adjective swap, but
    # `important to humans` / `vital to the process` are ordinary adjective
    # frames and must stay substitutable.
    _TO_VERBS = {
        "note", "noting", "know", "consider", "remember", "emphasize",
        "highlight", "mention", "observe", "state", "say", "see", "understand",
        "recognize",
    }
    if source_word.lower() in {"important", "key", "main", "vital", "crucial", "essential", "significant"} and n == "to":
        after_to = nxt[1] if len(nxt) > 1 else ""
        if after_to in _TO_VERBS:
            return False
    if source_word.lower() in {"important", "key", "main"} and n in {"note", "noting"}:
        return False

    if frame in {"adjective_before_noun", "attributive_adjective"}:
        return n not in {"", "and", "or", "but", "is", "are", "was", "were", "to", "for", "in", "on", "with", "that", "this"}
    if frame in {"predicative_adjective"}:
        return p in {"is", "are", "was", "were", "seems", "appears", "be"} or n in {"and", "or", "but", "that", "for", "to"}
    if frame == "sentence_opening":
        return p == "" or p.endswith(".") or p.endswith("!") or p.endswith("?")
    if frame == "closing":
        return n in {"", ".", "!", "?"} or n == ""
    if frame == "verb" or pos == "verb":
        return p not in {"is", "are", "was", "were"}
    if frame == "noun" or pos == "noun":
        return n not in {"is", "are", "was", "were"}
    return True


def grammar_ok(text: str) -> bool:
    if _A_BEFORE_VOWEL.search(text) or _AN_BEFORE_CONSONANT.search(text):
        return False
    if _PREDICATIVE_TO_VERB.search(text) or _BAD_PREDICATIVE.search(text):
        return False
    # Reject unsafe adjective+to+verb inserted by a substitution; `key to X` needs a noun.
    if _ADJ_TO_VERB.search(text):
        # allow `key to success` style only if word after `to` is not a verb-ish note
        m = _ADJ_TO_VERB.search(text)
        if m and m.group(0).lower().split(" to ")[1].split()[0] in {"note", "know", "consider", "remember", "emphasize", "highlight", "mention", "observe", "state", "say", "see", "understand", "recognize", "noting"}:
            return False
    lowered = text.lower()
    for bad in _BAD_COLLOCATIONS:
        if bad in lowered:
            return False
    return True


def replaced_collocation_ok(source: str, candidate: str) -> bool:
    if not grammar_ok(candidate):
        return False
    bigrams = common_bigrams()
    if not bigrams:
        return True
    src = set(_WORD.findall(source.lower()))
    for i, word in enumerate(_WORD.findall(candidate.lower())):
        if word in src:
            continue
        before = _WORD.findall(candidate.lower())
        left = before[i - 1] if i > 0 else ""
        right = before[i + 1] if i + 1 < len(before) else ""
        # Only reject if a new bigram is in a curated bad set; don't overfire on tiny table.
        if f"{left} {word}" in _BAD_COLLOCATIONS or f"{word} {right}" in _BAD_COLLOCATIONS:
            return False
    return True
