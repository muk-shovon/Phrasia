"""Shallow abstract -ing tails: split or relativise only for the same subject.

Section 15 of the catalog marks tails such as ", highlighting ..." as droppable
when they add no fact. When the tail carries a number, name or other fact that
must be kept, this operation reattaches it to the main clause's subject:

    The policy cuts costs, highlighting a 2024 gap.
      -> The policy cuts costs. The policy highlights a 2024 gap.
      -> The policy, which highlights a 2024 gap, cuts costs.

A rewrite is offered only when the main clause has one clear subject and no
competing reference; otherwise the sentence is left alone.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from backend.engine import meaning, morphology, validators
from backend.engine.operations import split_merge
from backend.engine.operations.base import Candidate, Context
from backend.engine.skill import scan as scanner

_MARKER = (
    r"highlighting|underscoring|emphasizing|emphasising|reflecting|symbolizing|"
    r"contributing to|cultivating|fostering|encompassing|showcasing|ensuring|enhancing"
)
_TAIL = re.compile(
    rf"^(?P<main>.+?),\s*(?P<marker>{_MARKER})\s+"
    r"(?P<tail>[^;:!?—–]{1,140}?)(?P<stop>[.!?])?$",
    re.IGNORECASE,
)
_PROTECTED = re.compile(
    r"\[PHRASIA_[A-Z_]+\d*\]|(?:https?://|www\.)|[\"“”`—–;:]",
    re.IGNORECASE,
)
_PASSIVE = re.compile(
    r"\b(?:is|are|was|were|be|been|being)\s+"
    r"\b(?:\w+(?:ed|en|wn|de)|built|sent|found|made|given|shown|chosen)\b",
    re.IGNORECASE,
)
_PRONOUN_SUBJECTS = {"i", "you", "we", "they", "he", "she"}
_OBJECT_PRONOUNS = {"him", "her", "them", "us", "me", "his", "their", "its", "my", "our", "your"}
_OPTIONS: dict[str, Any] = {"replace_dashes": True, "straight_quotes": True}
RISK = 1


def _words(value: str) -> list[str]:
    return [word.lower() for word in re.findall(r"[A-Za-z][A-Za-z'-]*", value or "")]


def _competing_reference(subject: str, predicate: str) -> bool:
    subject_words = set(_words(subject))
    predicate_words = set(_words(predicate))
    if predicate_words & (_OBJECT_PRONOUNS - subject_words):
        return True
    subject_names = {
        word for word in re.findall(r"\b[A-Z][a-z]{2,}\b", subject)
    }
    predicate_names = set(re.findall(r"\b[A-Z][a-z]{2,}\b", predicate))
    return bool(predicate_names - subject_names)


def guard_reasons(text: str, context: Context | None = None) -> list[str]:
    """Return the exact reasons a shallow -ing tail may not be reshaped."""
    value = (text or "").strip()
    match = _TAIL.match(value)
    if not match:
        return ["not_shallow_ing"]
    if _PROTECTED.search(value):
        return ["protected_token"]
    main = match.group("main").strip()
    tail = match.group("tail").strip()
    if _PASSIVE.search(main):
        return ["passive_main"]
    parsed = split_merge.subject_predicate(main)
    if parsed is None:
        return ["no_clear_subject"]
    subject, predicate = parsed
    if len(subject.split()) > 8:
        return ["long_subject"]
    if _competing_reference(subject, predicate):
        return ["competing_reference"]
    if not tail or len(tail.split()) > 20:
        return ["bad_tail"]
    return []


def _agreement(subject: str, predicate: str) -> str:
    head = subject.lower().split()[-1]
    if head in {"i", "you", "we", "they"}:
        return head
    if head in {"he", "she", "it"}:
        return "It"
    verb = predicate.lower().split()[0]
    if verb in {"am", "is", "was", "has", "does"}:
        return "It"
    if verb in {"are", "were", "have", "do"}:
        return "They"
    if verb.endswith("s") and not verb.endswith("ss"):
        return "It"
    if head.endswith("s") and not head.endswith("ss"):
        return "They"
    return "It"


def _finite_form(marker: str, agreement: str) -> str:
    value = marker.lower().strip()
    suffix = ""
    if value == "contributing to":
        value, suffix = "contribute", " to"
    base = morphology.infinitive(value)
    return morphology.present(base, agreement) + suffix


def _new_tell(text: str, candidate: str) -> bool:
    before = Counter(str(tell.get("id", "")) for tell in scanner.scan(text, _OPTIONS, gated=False))
    after_tells = scanner.scan(candidate, _OPTIONS, gated=False)
    after = Counter(str(tell.get("id", "")) for tell in after_tells)
    # The marker's own finite form (highlighting -> highlights) is not a new tell.
    text_families: set[str] = set()
    for word in re.findall(r"[A-Za-z']+", text):
        text_families |= morphology.family(word)
    for tell in after_tells:
        if tell.get("id") == "ai-words" and (
            morphology.family(str(tell.get("snippet", ""))) & text_families
        ):
            after["ai-words"] -= 1
    return any(count > before.get(tell_id, 0) for tell_id, count in after.items())


def _safe(text: str, candidate: str) -> bool:
    ok, _reasons = validators.validate(text, candidate, content_min=0.9, length_max=1.4)
    return bool(
        ok
        and validators.preserve_voice(text, candidate)
        and meaning.check(text, candidate)[0]
        and not _new_tell(text, candidate)
    )


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    value = (text or "").strip()
    if guard_reasons(value, context):
        return []
    match = _TAIL.match(value)
    assert match is not None
    main = match.group("main").strip()
    marker = match.group("marker").strip()
    tail = match.group("tail").strip()
    stop = match.group(4) or "."
    subject, predicate = split_merge.subject_predicate(main)
    assert subject is not None and predicate is not None
    verb = _finite_form(marker, _agreement(subject, predicate))

    out: list[Candidate] = []
    separate = f"{main}{stop} {subject} {verb} {tail}{stop}"
    if _safe(value, separate):
        out.append(Candidate(
            text=separate,
            operation="shallow_ing",
            risk=RISK,
            detail="abstract -ing tail -> same-subject clause",
        ))

    if main.lower().startswith(subject.lower()):
        head = subject.lower().split()[-1]
        pronoun = "who" if head in _PRONOUN_SUBJECTS or (
            subject[:1].isupper() and " " not in subject.strip()
        ) else "which"
        relative = f"{subject}, {pronoun} {verb} {tail}, {predicate}{stop}"
        if _safe(value, relative):
            out.append(Candidate(
                text=relative,
                operation="shallow_ing",
                risk=RISK,
                detail="abstract -ing tail -> same-subject relative clause",
            ))
    return out
