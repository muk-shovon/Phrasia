"""Triad reshape. Break forced three-item lists; never drop an item.

The third item can be moved into a following sentence only when it is a
real clause with its own finite verb. A bare noun list is left alone: a
cosmetic ", plus C" tail is exactly the degraded edit the fluency gate
rejects. At most one triad per paragraph is reshaped. If any item carries
a number, name, negation, hedge, quantifier, locked keyword, protected
token or document term, the three-item count is meaning-needed and the
triad is left alone.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from backend.engine import lexicon, meaning, validators
from backend.engine.operations.base import Candidate, Context
from backend.engine.skill import scan as scanner

_TRIAD = re.compile(
    r"^(?P<a>[^,.!?]+?),\s+(?P<b>[^,.!?]+?),\s+(?:and\s+)?(?P<c>[^.!?]+?)([.!?])?$",
    re.IGNORECASE,
)
_RISK = 1
_OPTIONS: dict[str, Any] = {"replace_dashes": True, "straight_quotes": True}
_PROTECTED = re.compile(r"\[PHRASIA_[A-Z_]+\d*\]|(?:https?://|www\.)|[\"“”`]")
_RELATIVE_TAIL = re.compile(r"\b(?:that|which|who|whom|whose)\b.*$", re.I)
_NUMBER = re.compile(r"\d")
_NAME = re.compile(r"\b[A-Z][A-Za-z]{2,}\b")
_NAME_STOP = {
    "The", "This", "That", "These", "Those", "It", "He", "She", "They", "We",
    "You", "There", "Here", "Now", "So", "But", "And", "In", "On", "At", "For",
    "From", "With", "By", "As", "To", "Of", "While", "Because", "If", "When",
    "Where", "After", "Before", "Overall", "Today", "Historically", "Finally",
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
    "January", "February", "March", "April", "May", "June", "July", "August",
    "September", "October", "November", "December",
}
_FINITE = {
    "am", "is", "are", "was", "were", "be", "been", "have", "has", "had",
    "do", "does", "did", "can", "could", "will", "would", "shall", "should",
    "may", "might", "must",
}
# Base forms used only to tell a finite verb from a noun ending in -s.
_VERB_STEMS = {
    "affect", "answer", "ask", "build", "buy", "change", "cite", "close",
    "cover", "cut", "emphasize", "expand", "fall", "follow", "give", "grow",
    "help", "highlight", "improve", "include", "increase", "join", "keep",
    "launch", "lead", "leave", "like", "make", "meet", "move", "need",
    "offer", "open", "pass", "pay", "plan", "provide", "reach", "read",
    "reduce", "remain", "rest", "review", "rise", "run", "save", "sell",
    "share", "ship", "show", "speak", "start", "support", "take", "tell",
    "test", "use", "want", "work", "write",
}
_QUANTIFIERS = {
    "all", "always", "any", "both", "each", "every", "few", "many", "much",
    "never", "none", "often", "several", "some", "usually", "various", "very",
}


def _words(value: str) -> list[str]:
    return [word.lower() for word in re.findall(r"[A-Za-z][A-Za-z'-]*", value or "")]


def _items(text: str) -> tuple[str, str, str, str] | None:
    match = _TRIAD.match((text or "").strip())
    if not match:
        return None
    a = match.group("a").strip()
    b = match.group("b").strip()
    c = match.group("c").strip()
    if not a or not b or not c:
        return None
    return a, b, c, match.group(4) or "."


def _predicate_like(item: str) -> bool:
    words = _words(item)
    if not words:
        return False
    first = words[0]
    if first in _FINITE:
        return True
    if len(first) <= 3 or not first.endswith("s") or first.endswith(("ss", "us")):
        return False
    return first[:-1] in _VERB_STEMS or first[:-2] in _VERB_STEMS


def guard_reasons(text: str, context: Context | None = None) -> list[str]:
    """Return why a triad may not be reshaped."""
    ctx = context or Context()
    parsed = _items(text)
    if parsed is None:
        return ["not_triad"]
    if _PROTECTED.search(text or ""):
        return ["protected_token"]
    if _predicate_like(parsed[2]) and not _predicate_like(parsed[1]):
        # "Subject, appositive, predicate" is not a three-item list.
        return ["predicate_third_item"]
    reasons: list[str] = []
    for index, item in enumerate(parsed[:3]):
        lowered = set(_words(item))
        if _NUMBER.search(item):
            reasons.append("number")
        names = list(_NAME.finditer(item))
        if index == 0:
            # The first word of a sentence is capitalised by grammar, not
            # because it is a proper name.
            names = [match for match in names if match.start() > 0]
        if any(match.group(0) not in _NAME_STOP for match in names):
            reasons.append("name")
        if lowered & (set(lexicon.HEDGES) | set(lexicon.NEGATIONS)):
            reasons.append("hedge_or_negation")
        if lowered & _QUANTIFIERS:
            reasons.append("quantifier")
        if any(word and word.lower() in item.lower() for word in ctx.locked_keywords):
            reasons.append("locked_keyword")
        if any(term and term.lower() in item.lower() for term in ctx.document_terms):
            reasons.append("document_term")
    return list(dict.fromkeys(reasons))


def _standalone_clause(item: str) -> bool:
    # A relative tail ("... a long tail that it uses to swish flies") is not a
    # main clause: its verb belongs to the relative clause, so ignore it when
    # judging whether the item can stand alone as a sentence.
    core = _RELATIVE_TAIL.sub("", item).strip() or item
    words = _words(core)
    if len(words) < 3:
        return False
    for word in words:
        if word in _FINITE:
            return True
        if word.endswith("ed") and len(word) > 4:
            return True
        if word.endswith("s") and word[:-1] in _VERB_STEMS:
            return True
    return False


def _new_tell(text: str, candidate: str) -> bool:
    before = Counter(str(tell.get("id", "")) for tell in scanner.scan(text, _OPTIONS, gated=False))
    after = Counter(str(tell.get("id", "")) for tell in scanner.scan(candidate, _OPTIONS, gated=False))
    return any(count > before.get(tell_id, 0) for tell_id, count in after.items())


def _safe(text: str, candidate: str) -> bool:
    ok, _ = validators.validate(text, candidate, content_min=0.9, length_max=1.4)
    if not ok or not validators.preserve_voice(text, candidate):
        return False
    if not meaning.check(text, candidate)[0]:
        return False
    return not _new_tell(text, candidate)


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    ctx = context or Context()
    parsed = _items(text)
    if parsed is None or guard_reasons(text, ctx):
        return []
    a, b, c, stop = parsed
    out: list[Candidate] = []
    if _standalone_clause(c):
        split_text = f"{a} and {b}. {c[0].upper() + c[1:]}{stop}".replace("..", ".")
        if _safe(text, split_text):
            out.append(Candidate(
                text=split_text,
                operation="triad_reshape",
                risk=_RISK,
                detail="third item moved into a following clause",
            ))
    return out
