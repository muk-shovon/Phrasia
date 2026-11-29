"""Section 27/28 generic phrase rewrite by PATTERN templates, not topic words."""
from __future__ import annotations

import re

from backend.engine.operations.base import Candidate, Context

# (pattern, replacement, risk). Replacements are alternatives chosen by seed.
_TEMPLATES: list[tuple[str, list[str], int]] = [
    (r"\bplays? a (?:[a-z]+ )?role in\b", ["matters for", "is central to", "is part of"], 1),
    (r"\bplays? a (?:[a-z]+ )?role\b", ["matters", "is central"], 1),
    (r"\bis (?:vital|essential|crucial|indispensable|immense|invaluable|remarkable|significant) for\b", ["is relied on for", "helps with"], 1),
    (r"\b(?:vital|essential|crucial|indispensable|immense|invaluable|remarkable|significant)\b", ["key", "important", "central"], 1),
    (r"\bone of the most [a-z]+ [a-z]+\b", ["among the top", "a notable", "one of the leading"], 1),
    (r"\bserves as\b", ["is"], 0),
    (r"\bstands as\b", ["is"], 0),
    (r"\bfunctions as\b", ["is"], 0),
    (r"\ba testament to\b", ["shows", "reflects"], 1),
    (r"\bin today'?s [a-z\s]+,\s*", ["", "Today, "], 1),
    (r"\bit is important to note that\b", ["", "Note that"], 1),
    (r"\bit is worth noting that\b", ["", "Note that"], 1),
    (r"\bworldwide\b", ["around the world", "globally", ""], 1),
    (r"\bglobally\b", ["worldwide", ""], 1),
    (r"\bnot only\b(?P<a>.{1,80}?)\bbut also\b", ["also", "and"], 1),  # handled conservatively below
]

_STOCK_OPENERS = re.compile(
    r"^(?:historically|today|overall|additionally|moreover|furthermore|ultimately|in conclusion)[,:]?\s+",
    re.IGNORECASE,
)
_EMPTY_INTENSIFIERS = re.compile(r"\b(very|really|quite|extremely|incredibly)\s+", re.IGNORECASE)


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    ctx = context or Context()
    out: list[Candidate] = []
    for pattern, replacements, risk in _TEMPLATES:
        if not re.search(pattern, text, re.IGNORECASE):
            continue
        for replacement in replacements:
            candidate = re.sub(pattern, replacement, text, count=1, flags=re.IGNORECASE).strip()
            candidate = re.sub(r"\s{2,}", " ", candidate)
            if candidate and candidate != text:
                out.append(Candidate(text=candidate, operation="generic", risk=risk, detail=pattern))
    candidate = _STOCK_OPENERS.sub("", text).strip()
    if candidate != text:
        out.append(Candidate(text=candidate, operation="opener", risk=1, detail="stock opener"))
    candidate = _EMPTY_INTENSIFIERS.sub("", text).strip()
    if candidate != text:
        out.append(Candidate(text=candidate, operation="plain_writing", risk=1, detail="empty intensifier"))
    return out
