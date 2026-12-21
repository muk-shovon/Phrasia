"""Split a restrictive `that` clause after a copular predicate nominal.

`They are herbivores that mostly eat grass, hay, and leaves.`
-> `They are herbivores. They mostly eat grass, hay, and leaves.`

The `that` must be the subject of the relative clause, and the main clause
must be a copular statement (`X is/are Y`) with no internal punctuation:

- `X is Y that <verb phrase>` -> `X is Y. It <verb phrase>`
- `X are Y that <verb phrase>` -> `X are Y. They <verb phrase>`
- a leading subject pronoun is resolved from the clause itself.

Rejected when the relative begins with another subject/object pronoun
(`a tool that we use`), when the main clause ends on a copula/determiner
(`the fact is that ...` is a complement clause), or when the first word of
the relative is not recognisably a verb/auxiliary/adverb+verb. Only a
candidate is produced; the caller validates meaning, voice and grammar.
"""
from __future__ import annotations

import re

from backend.engine import validators
from backend.engine.operations.base import Candidate, Context
from backend.engine.operations.split_participial import _FINITE, _PROTECTED, _independent_clause

RISK = 1
_RESTRICTIVE = re.compile(
    r"^(?P<before>[^,;:—–]+?)\s+that\s+(?P<rel>.+?)(?P<stop>[.!?])?$",
    re.I,
)
_COPULA = re.compile(r"\b(?:is|are|was|were)\b", re.I)
_BAD_BEFORE_END = {
    "the", "a", "an", "this", "that", "these", "those", "of", "to", "in", "on",
    "at", "for", "with", "by", "from", "and", "or", "but", "as", "than",
    "is", "are", "was", "were", "be", "been", "being", "has", "have", "had",
}
_BAD_REL_START = {
    "it", "they", "we", "you", "he", "she", "i", "him", "her", "them", "us",
    "me", "his", "its", "their", "our", "your", "my", "this", "these", "those",
    "the", "a", "an", "and", "or", "but", "to", "of", "for", "in", "on", "at",
}


def _subject(before: str) -> str | None:
    first = re.match(r"\s*(?P<p>I|You|We|They|He|She|It)\b", before)
    if first:
        pronoun = first.group("p").lower()
        return {
            "i": "I", "you": "You", "we": "We", "they": "They",
            "he": "He", "she": "She", "it": "It",
        }[pronoun]
    words = {word.lower() for word in re.findall(r"[A-Za-z]+", before)}
    if words & {"are", "were"}:
        return "They"
    if words & {"is", "was"}:
        return "It"
    return None


def _rel_starts_with_verb(rel: str) -> bool:
    tokens = [token.lower() for token in re.findall(r"[A-Za-z]+", rel)]
    if not tokens:
        return False
    index = 0
    while index < len(tokens) and tokens[index].endswith("ly"):
        index += 1
    if index >= len(tokens):
        return False
    first = tokens[index]
    if first in _BAD_REL_START:
        return False
    return first in _FINITE or validators._has_finite_verb([first])


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    value = (text or "").strip()
    if not value or _PROTECTED.search(value):
        return []
    if "—" in value or "–" in value or re.search(r"\s--\s", value):
        return []
    stop = value[-1] if value[-1:] in ".!?" else "."
    body = value.rstrip(".!?").strip()
    match = _RESTRICTIVE.match(body)
    if not match:
        return []
    before = match.group("before").strip()
    rel = match.group("rel").strip()
    before_words = re.findall(r"[A-Za-z][A-Za-z'-]*", before)
    if (
        not _independent_clause(before)
        or not _COPULA.search(before)
        or len(before_words) < 3
        or before_words[-1].lower() in _BAD_BEFORE_END
        or len(rel.split()) < 2
        or not _rel_starts_with_verb(rel)
    ):
        return []
    subject = _subject(before)
    if not subject:
        return []
    return [Candidate(
        text=f"{before}{stop} {subject} {rel}{stop}",
        operation="split_restrictive",
        risk=RISK,
        detail="restrictive that-clause -> separate sentence",
    )]
