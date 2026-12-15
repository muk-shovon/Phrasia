"""Vary a repeated sentence opening without removing or inventing content.

The catalog flags three consecutive sentences with the same opening key. This
operation handles the adjacent pair by adding a single safe additive connector
to the later sentence. It never drops a word, changes grammatical voice, or rewrites the
subject, so the meaning guard is straightforward: all original content remains
and no new fact is introduced.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from backend.engine import meaning, sentences, validators
from backend.engine.operations.base import Candidate, Context
from backend.engine.skill import scan as scanner

_CONNECTOR = "Also"
_OPTIONS: dict[str, Any] = {"replace_dashes": True, "straight_quotes": True}
_LIST_MARKER = re.compile(r"^\s*(?:[•*-]|\d+[.)])\s")
_PROTECTED = re.compile(r"\[PHRASIA_[A-Z_]+\d*\]|https?://|www\.|[\"“”`]")
_BLOCK_START = re.compile(
    r"^(?:and|but|or|so|yet|while|although|because|if|when|where|since|unless|"
    r"until|also|still|even|finally|therefore|however|moreover|furthermore)\b",
    re.IGNORECASE,
)
_LOWER_AFTER_CONNECTOR = {
    "a", "an", "the", "this", "that", "these", "those", "it", "he", "she",
    "they", "we", "you", "there", "here", "now", "in", "on", "at", "for",
    "from", "with", "by", "as", "to", "of", "one", "two", "three", "first",
    "second", "next", "last", "most", "some", "many", "all", "each", "every",
}


def _after_connector(body: str) -> str:
    if not body:
        return body
    first = re.match(r"[A-Za-z]+", body)
    if not first:
        return body
    word = first.group(0)
    if word == "I" or (word.isupper() and len(word) > 1):
        return body
    if word.lower() not in _LOWER_AFTER_CONNECTOR:
        return body
    return word.lower() + body[first.end():]


def _words(value: str) -> list[str]:
    return [word.lower() for word in re.findall(r"[A-Za-z][A-Za-z'-]*", value or "")]


def guard_reasons(text: str, context: Context | None = None) -> list[str]:
    """Return the exact reasons this opener may not be varied."""
    ctx = context or Context()
    previous = (ctx.previous or "").strip()
    current = (text or "").strip()
    reasons: list[str] = []
    if not previous or not current:
        return ["missing_adjacent_sentence"]
    if len(sentences.texts(text or "")) != 1:
        return ["not_single_sentence"]
    from backend.engine.skill.scan import opening_key

    key = opening_key(previous)
    if not key or key != opening_key(current):
        return ["not_repeated_opening"]
    if len(_words(current)) < 4:
        reasons.append("too_short")
    if current.endswith("?"):
        reasons.append("question")
    if previous.endswith("?"):
        reasons.append("previous_question")
    if _LIST_MARKER.match(text or "") or _PROTECTED.search(current):
        reasons.append("protected_or_list_item")
    if _BLOCK_START.match(current):
        reasons.append("already_marked")
    return list(dict.fromkeys(reasons))


def _new_tell(text: str, candidate: str) -> bool:
    before = Counter(str(tell.get("id", "")) for tell in scanner.scan(text, _OPTIONS, gated=False))
    after = Counter(str(tell.get("id", "")) for tell in scanner.scan(candidate, _OPTIONS, gated=False))
    return any(count > before.get(tell_id, 0) for tell_id, count in after.items())


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    """Add one safe connector to the second of two matching openers."""
    ctx = context or Context()
    reasons = guard_reasons(text, ctx)
    if reasons:
        return []
    trailing = text[len(text.rstrip()):]
    body = text.rstrip()
    stop = ""
    if body and body[-1] in ".!?":
        stop = body[-1]
        body = body[:-1]
    candidate = f"{_CONNECTOR}, {_after_connector(body)}{stop}{trailing}"
    ok, validation_reasons = validators.validate(
        text,
        candidate,
        content_min=0.9,
        length_max=1.4,
        # Targeted fix only: guard_reasons already proved a repeated opener.
        allow_also_opener=True,
    )
    if not ok:
        return []
    if not validators.preserve_voice(text, candidate):
        return []
    meaning_ok, _meaning_reasons = meaning.check(text, candidate)
    if not meaning_ok:
        return []
    if _new_tell(text, candidate):
        return []
    return [Candidate(
        text=candidate,
        operation="repeated_opening",
        risk=1,
        detail="repeated opener varied",
    )]
