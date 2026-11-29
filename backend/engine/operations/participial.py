"""Participial/-ing tail -> relative clause or separate short sentence."""
from __future__ import annotations

import re

from backend.engine.operations.base import Candidate, Context

_TAIL = re.compile(r"^(?P<main>.+?),\s*(?P<ing>\w+ing\b(?:\s+[^,.!?]+)?)([.!?])?$", re.I)
# Sections 13 and 15 abstract tails need a same-subject rewrite. Leaving them
# to this generic rule invents "The result is marking ..." clauses.
_SHALLOW = (
    "highlighting", "underscoring", "emphasizing", "reflecting", "symbolizing",
    "contributing", "cultivating", "fostering", "encompassing", "showcasing",
    "ensuring", "marking", "shaping", "cementing", "solidifying",
    "establishing", "representing",
)


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    m = _TAIL.match(text.strip())
    if not m:
        return []
    if m.group("ing").strip().lower().split()[0] in _SHALLOW:
        return []
    main = m.group("main").strip()
    ing = m.group("ing").strip()
    stop = m.group(3) or "."
    relative = f"{main}, which is {ing}{stop}"
    separate = f"{main}. The result is {ing}{stop}"
    return [
        Candidate(text=relative, operation="participial", risk=1, detail="relative clause"),
        Candidate(text=separate, operation="participial", risk=2, detail="separate sentence"),
    ]
