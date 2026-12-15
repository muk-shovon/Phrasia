"""Dash appositive handling.

`X — Y — verb` -> `X, which is Y, verb`. Parenthetical appositives become
relative clauses only when no protected span is inside. Preconditions: clear
appositive boundary, non-empty `X` and `Y`, main verb present. No voice change.
"""
from __future__ import annotations

import re

from backend.engine.operations.base import Candidate, Context

_DASH = re.compile(
    r"\b(?P<x>[A-Za-z][\w ]{0,60}?)\s*[—–-]\s*(?P<y>[A-Za-z][\w ]{0,80}?)\s*[—–-]\s*(?P<rest>\w+)",
    re.IGNORECASE,
)
_RISK = 1


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    match = _DASH.search(text)
    if not match:
        return []
    x = match.group("x").strip()
    y = match.group("y").strip()
    rest = match.group("rest")
    if not x or not y or "[PHRASIA_PROTECT_" in x + y:
        return []
    candidate = text[:match.start()] + f"{x}, which is {y}, {rest}" + text[match.end():]
    return [Candidate(text=candidate, operation="dash_appositive", risk=_RISK, detail="dash appositive to relative clause")]
