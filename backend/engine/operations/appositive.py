"""Appositive/dash handling: X—Y—verb -> X, which is Y, verb."""
from __future__ import annotations

import re

from backend.engine.operations.base import Candidate, Context

_DASH = re.compile(r"\b(?P<x>[A-Za-z][\w ]{0,60}?)\s*[—-]\s*(?P<y>[A-Za-z][\w ]{0,80}?)\s*[—-]\s*(?P<rest>\w+)", re.I)
_PAREN = re.compile(r"\((?P<y>[^()]{1,80})\)", re.I)


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    out: list[Candidate] = []
    m = _DASH.search(text)
    if m:
        candidate = text[:m.start()] + f"{m.group('x')}, which is {m.group('y')}, {m.group('rest')}" + text[m.end():]
        out.append(Candidate(text=candidate, operation="appositive", risk=1, detail="dash appositive"))
    if _PAREN.search(text):
        candidate = _PAREN.sub(lambda p: ", which is " + p.group("y").strip() + ",", text)
        if candidate != text:
            out.append(Candidate(text=candidate, operation="appositive", risk=1, detail="parenthetical"))
    return out
