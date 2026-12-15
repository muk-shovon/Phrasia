"""Cut content-free filler with a dedicated deletion guard.

This is deliberately separate from the lexical drop guard in ``skill.apply``.
Only catalogued tier-A/B ``drop`` patterns, whitelisted empty intensifiers and
catalogued sentence-initial fluff are eligible. Anything carrying a number,
name, negation, hedge, quantifier, technical term, locked keyword, list item or
unique fact is kept.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from backend.engine import lexicon, validators
from backend.engine.operations.base import Candidate, Context
from backend.engine.skill import scan as scanner

# Each deletion category has its own content threshold; there is no single
# global deletion number for the engine.
CONTENT_MIN: dict[str, float] = {
    "catalog_drop": 0.90,
    "initial_fluff": 0.90,
    "filler_intensifier": 0.95,
    "whole_sentence": 0.95,
}

_FILLER_WORDS = {
    "very", "really", "quite", "truly", "incredibly", "extremely",
    "absolutely", "definitely", "clearly", "obviously", "basically",
    "actually", "essentially", "utterly", "totally",
}
_NONFACT_CONTENT = {
    "ado", "again", "absolutely", "actually", "ahead", "basically", "bright",
    "certainly", "clearly", "course", "definitely", "dive", "down", "dramatic",
    "essential", "essentially", "explore", "farther", "forward", "fragment",
    "further", "great", "help", "helps", "here", "honestly", "hope", "important",
    "in", "know", "lesson", "let", "let's", "like", "look", "major", "marking", "matter",
    "matters", "note", "notes", "obviously", "okay", "overview", "point",
    "question", "real", "read", "remember", "result", "right", "sink", "step",
    "stuff", "summary", "takeaway", "thing", "things", "totally", "truly",
    "ultimately", "whole", "win", "worth", "obviously", "clearly", "definitely",
}
_QUANTIFIERS = {
    "all", "almost", "any", "around", "about", "both", "each", "either",
    "every", "few", "many", "most", "mostly", "much", "neither", "no",
    "none", "several", "some",
}
_NAME = re.compile(r"\b[A-Z][A-Za-z]+\b")
_NAME_STOP = {
    "A", "An", "At", "Because", "Certainly", "Clearly", "Definitely", "Don't",
    "Essentially", "For", "Fundamentally", "Great", "He", "Here", "Honestly",
    "However", "I", "In", "It", "Its", "Let", "Let's", "Look", "Mostly", "No", "Now",
    "Okay", "Overall", "Quick", "Real", "She", "So", "That", "The", "Their",
    "There", "These", "They", "This", "Those", "Through", "To", "Today",
    "Ultimately", "We", "Well", "What", "When", "Where", "While", "With",
    "Without", "You",
}
_PROTECTED = re.compile(
    r"\[PHRASIA_[A-Z_]+\d*\]|(?:https?://|www\.)[^\s<>\"']+"
    r"|\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|[\"“”`]"
)
_NEG_CONTRACTION = re.compile(
    r"\b(?:don't|doesn't|didn't|isn't|aren't|wasn't|weren't|won't|can't|"
    r"couldn't|shouldn't|wouldn't|haven't|hasn't|hadn't)\b",
    re.IGNORECASE,
)
_TECHNICAL = re.compile(r"\b[A-Za-z][A-Za-z-]{9,}\b")
_LIST_MARKER = re.compile(r"(?:^|\s)(?:[•*-]|\d+[.)])\s")
_INITIAL_FLUFF = re.compile(
    r"^(?:so|ok|okay|alright|well|look|now|honestly|basically|actually|"
    r"simply|clearly|obviously)\s*[,:]\s*",
    re.IGNORECASE,
)
_INTENSIFIER = re.compile(
    r"\b(?P<word>very|really|quite|truly|incredibly|extremely|absolutely|"
    r"definitely|clearly|obviously|basically|actually|essentially|utterly|"
    r"totally)\b\s*",
    re.IGNORECASE,
)
_TERMINAL = re.compile(r"[.!?][\"'”’)\]]*$")


@dataclass
class Decision:
    """One proposed cut and the exact reason it was kept or applied."""

    candidate: Candidate
    reasons: list[str]
    rule: str
    snippet: str
    category: str
    accepted: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "operation": self.candidate.operation,
            "category": self.category,
            "rule": self.rule,
            "snippet": self.snippet,
            "candidate": self.candidate.text,
            "accepted": self.accepted,
            "reasons": list(self.reasons),
            "content_min": self.candidate.content_min,
        }


@lru_cache(maxsize=1)
def _catalog_drops() -> dict[str, dict[str, Any]]:
    return {
        str(item["id"]): item
        for item in scanner.catalog()
        if str(item.get("handler")) == "drop"
        and str(item.get("tier")) in {"A", "B"}
        and int(item.get("meaning_risk", 3)) <= 2
    }


def _words(value: str) -> list[str]:
    return [word.lower() for word in re.findall(r"[A-Za-z][A-Za-z'-]*", value or "")]


def _normalise(value: str) -> str:
    return " ".join((value or "").split())


def _is_whole_sentence(text: str, snippet: str) -> bool:
    # Catalog patterns usually stop before the terminal period, so compare the
    # sentence bodies without punctuation as well as their normalised forms.
    left = _normalise(text)
    right = _normalise(snippet)
    return bool(snippet) and (
        left == right
        or left.rstrip(".!?\"'”’)]") == right.rstrip(".!?\"'”’)]")
    )


def _has_name(span: str) -> bool:
    return any(
        match.group(0) not in _NAME_STOP
        for match in _NAME.finditer(span)
        if not match.group(0).isupper()
    )


def guard_reasons(
    span: str,
    context: Context | None = None,
    *,
    catalog_authorized: bool = False,
) -> list[str]:
    """Return exact reasons why this span may not be deleted."""
    ctx = context or Context()
    value = (span or "").strip()
    reasons: list[str] = []
    if not value:
        return ["empty_span"]
    if _PROTECTED.search(value):
        reasons.append("protected_token")
    if re.search(r"\d", value):
        reasons.append("number")
    if _has_name(value):
        reasons.append("name")
    lowered = set(_words(value))
    if (lowered & (HEDGES := set(lexicon.HEDGES) | set(lexicon.NEGATIONS))) or _NEG_CONTRACTION.search(value):
        reasons.append("hedge_or_negation")
    if lowered & _QUANTIFIERS:
        reasons.append("quantifier")
    if any(keyword and keyword.lower() in value.lower() for keyword in ctx.locked_keywords):
        reasons.append("locked_keyword")
    if catalog_authorized:
        if any(term and term.lower() in value.lower() for term in ctx.document_terms):
            reasons.append("technical_term")
        forbidden = sorted(
            word for word in lowered
            if lexicon.is_content(word) and word not in _FILLER_WORDS | _NONFACT_CONTENT
        )
        if forbidden:
            reasons.append("fact_carrying_modifier:" + forbidden[0])
    else:
        if _TECHNICAL.search(value):
            reasons.append("technical_term")
        content = [word for word in lowered if lexicon.is_content(word)]
        forbidden = [word for word in content if word not in _FILLER_WORDS]
        if forbidden:
            reasons.append("fact_carrying_modifier:" + sorted(forbidden)[0])
    if value.count(",") >= 2 or _LIST_MARKER.search(value):
        reasons.append("list_items")
    return list(dict.fromkeys(reasons))


def whole_sentence_reasons(text: str, context: Context | None = None) -> list[str]:
    """Extra guard applied only when an entire sentence would disappear."""
    ctx = context or Context()
    reasons = guard_reasons(text, ctx, catalog_authorized=True)
    outside = _normalise(text)
    if not outside:
        return reasons or ["empty_sentence"]
    # A whole-sentence catalog drop is allowed only when every content word is
    # non-factual filler and nothing unique would be lost from the passage.
    neighbour_text = " ".join(
        part for part in (ctx.previous, ctx.following, ctx.next_core) if part
    )
    neighbour_words = {
        word for word in _words(neighbour_text) if lexicon.is_content(word)
    }
    unique = sorted(
        word for word in _words(text)
        if lexicon.is_content(word) and word not in neighbour_words
        and word not in _FILLER_WORDS | _NONFACT_CONTENT
    )
    if unique:
        reasons.append("unique_fact:" + unique[0])
    return list(dict.fromkeys(reasons))


def _remove_span(text: str, start: int, end: int) -> str:
    candidate = text[:start] + text[end:]
    candidate = re.sub(r"[ \t]{2,}", " ", candidate)
    candidate = re.sub(r"[ \t]+([,.;:!?])", r"\1", candidate)
    candidate = re.sub(r"\.\s*\.+", ".", candidate)
    candidate = candidate.strip().lstrip(" .,:;")
    if candidate:
        candidate = candidate[:1].upper() + candidate[1:]
        match = _TERMINAL.search(text.rstrip())
        if match and not _TERMINAL.search(candidate):
            candidate += match.group(0)
    return candidate


def _new_tell(text: str, candidate: str) -> bool:
    options = {"replace_dashes": True, "straight_quotes": True}
    before = Counter(tell["id"] for tell in scanner.scan(text, options, gated=False))
    after = Counter(tell["id"] for tell in scanner.scan(candidate, options, gated=False))
    return any(count > before.get(tell_id, 0) for tell_id, count in after.items())


def _decision(
    text: str,
    start: int,
    end: int,
    *,
    rule: str,
    category: str,
    context: Context,
    catalog_authorized: bool,
) -> Decision:
    snippet = text[start:end].strip()
    whole = _is_whole_sentence(text, snippet)
    candidate_text = "" if whole else _remove_span(text, start, end)
    category = "whole_sentence" if whole else category
    min_content = CONTENT_MIN[category]
    candidate = Candidate(
        text=candidate_text,
        operation="cut_empty_filler",
        risk=2 if whole else 1,
        detail=rule + ": " + snippet,
        content_min=min_content,
        dropped=[snippet] if snippet else [],
        category=category,
    )
    reasons = (
        whole_sentence_reasons(text, context)
        if whole
        else guard_reasons(snippet, context, catalog_authorized=catalog_authorized)
    )
    decision = Decision(candidate, reasons, rule, snippet, category)
    if reasons or candidate_text == text.strip() or (not whole and not candidate_text):
        return decision
    if whole:
        accepted = not _new_tell(text, "")
    else:
        ok, validation_reasons = validators.validate(
            text,
            candidate_text,
            dropped_by_rule=[snippet],
            content_min=min_content,
            length_min=0.0,
        )
        if not ok:
            reasons.extend(validation_reasons)
        elif not validators.preserve_voice(text, candidate_text):
            reasons.append("voice")
        elif not validators.preserve_critical(text, candidate_text):
            reasons.append("critical")
        elif _new_tell(text, candidate_text):
            reasons.append("new_tell")
        accepted = ok and not reasons
    decision.reasons = list(dict.fromkeys(reasons))
    decision.accepted = accepted
    return decision


def best(text: str, context: Context | None = None) -> Candidate | None:
    """Return the safest eligible cut, recording every rejected candidate."""
    ctx = context or Context()
    options = {"replace_dashes": True, "straight_quotes": True}
    seen: set[tuple[int, int]] = set()
    decisions: list[Decision] = []

    for tell in scanner.scan(text, options, gated=False):
        rule = str(tell["id"])
        if rule not in _catalog_drops():
            continue
        start, end = map(int, tell["span"])
        if (start, end) in seen:
            continue
        seen.add((start, end))
        decisions.append(_decision(
            text, start, end, rule=rule, category="catalog_drop",
            context=ctx, catalog_authorized=True,
        ))

    for pattern, category in ((_INITIAL_FLUFF, "initial_fluff"), (_INTENSIFIER, "filler_intensifier")):
        for match in pattern.finditer(text):
            start, end = match.span()
            if (start, end) in seen:
                continue
            seen.add((start, end))
            rule = "empty_intensifier" if category == "filler_intensifier" else "sentence_initial_fluff"
            decisions.append(_decision(
                text, start, end, rule=rule, category=category,
                context=ctx, catalog_authorized=False,
            ))

    decisions.sort(key=lambda item: (
        0 if item.accepted else 1,
        item.candidate.text == "",
        -(len(item.snippet)),
        item.rule,
    ))
    for decision in decisions:
        ctx.cut_decisions.append(decision.as_dict())
    for decision in decisions:
        if decision.accepted:
            return decision.candidate
    return None


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    """Operation-registry entry point."""
    candidate = best(text, context)
    return [candidate] if candidate else []
