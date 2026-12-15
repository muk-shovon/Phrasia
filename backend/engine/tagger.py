"""A model-free lightweight POS/chunk tagger for English.

When the tagger is unsure, callers should skip an edit. No external corpora,
no model files, no network.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*|\d+(?:[.,]\d+)*|[^\sA-Za-z\d]")
_DETERMINERS = {"a", "an", "the", "this", "that", "these", "those", "my", "your", "his", "her", "its", "our", "their", "no", "some", "any", "each", "every"}
_PREPOSITIONS = {"in", "on", "at", "by", "for", "with", "without", "through", "from", "to", "of", "about", "into", "over", "under", "between", "among", "during", "before", "after", "since", "until", "within", "across", "despite"}
_COORDINATORS = {"and", "or", "but", "yet", "so", "nor"}
_SUBORDINATORS = {"because", "since", "as", "although", "though", "while", "when", "where", "if", "unless", "until", "before", "after", "whether", "that", "which", "who", "whom", "whose"}
_AUXILIARIES = {"am", "is", "are", "was", "were", "be", "been", "being", "do", "does", "did", "have", "has", "had", "can", "could", "may", "might", "must", "shall", "should", "will", "would"}
_PRONOUNS = {"i", "you", "he", "she", "it", "we", "they", "me", "him", "her", "us", "them", "this", "that", "these", "those", "who", "which"}
_RELATIVE = {"which", "who", "whom", "whose", "that"}


@dataclass
class Token:
    text: str
    lower: str
    tag: str
    chunk: str
    index: int


def _tag(lower: str, raw: str) -> str:
    if raw[:1].isdigit():
        return "CD"
    if raw[:1].isupper() and raw.lower() not in _PRONOUNS:
        return "NNP"
    if lower in _DETERMINERS:
        return "DT"
    if lower in _PREPOSITIONS:
        return "IN"
    if lower in _COORDINATORS:
        return "CC"
    if lower in _SUBORDINATORS:
        return "SUB"
    if lower in _RELATIVE:
        return "REL"
    if lower in _AUXILIARIES:
        return "AUX"
    if lower in _PRONOUNS:
        return "PRP"
    if lower.endswith("ly"):
        return "RB"
    if lower.endswith("ed"):
        return "VB"
    if lower.endswith("ing"):
        return "VBG"
    if lower.endswith("s") and not lower.endswith("ss"):
        return "VB"
    if lower.endswith(("ness", "tion", "sion", "ment", "ity", "ism", "er", "or")):
        return "NN"
    return "NN"


def tag(text: str) -> list[Token]:
    tokens = [m.group(0) for m in _WORD.finditer(text or "")]
    tagged: list[Token] = []
    for index, raw in enumerate(tokens):
        lower = raw.lower()
        if not raw[:1].isalnum():
            tag = "PUNCT"
        else:
            tag = _tag(lower, raw)
        tagged.append(Token(raw, lower, tag, "", index))
    # Very light chunking: noun chunk after determiner/adjective; verb chunk.
    for token in tagged:
        token.chunk = "NP" if token.tag in {"DT", "NN", "NNP", "JJ", "CD", "PRP"} else token.tag
    return tagged


def has_clause(text: str) -> bool:
    lowered = (text or "").lower()
    return any(marker in lowered for marker in (",", ";", " which ", " who ", " because ", " although ", " while ", " that ")) or "," in lowered


def has_participial_tail(text: str) -> bool:
    return bool(re.search(r",\s*\w+ing\b", (text or "").lower()))


def has_appositive(text: str) -> bool:
    return bool(re.search(r"\b\w+,\s+\w+,\s+\w+", text or ""))


def has_subordinator(text: str) -> bool:
    lowered = " " + (text or "").lower() + " "
    return any(f" {marker} " in lowered for marker in _SUBORDINATORS)
