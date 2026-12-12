"""Participial/-ing tail -> relative clause or separate short sentence."""
from __future__ import annotations

import re

from backend.engine.operations.base import Candidate, Context

_TAIL = re.compile(r"^(?P<main>.+?),\s*(?P<ing>\w+ing\b(?:\s+[^,.!?]+)?)([.!?])?$", re.I)
# Sections 13 and 15 abstract tails need a same-subject rewrite. Leaving them
# to this generic rule invents "The result is marking ..." clauses.
_SHALLOW = (
    "highlighting", "underscoring", "emphasizing", "emphasising", "reflecting", "symbolizing",
    "contributing", "cultivating", "fostering", "encompassing", "showcasing",
    "ensuring", "enhancing", "marking", "shaping", "cementing", "solidifying",
    "establishing", "representing",
)
_OPENERS = {
    "furthermore", "moreover", "however", "additionally", "therefore", "thus",
    "hence", "consequently", "nevertheless", "nonetheless", "meanwhile",
    "finally", "overall", "ultimately", "today", "historically",
}
_FINITE = {
    "can", "could", "will", "would", "may", "might", "must", "shall", "should",
    "is", "are", "was", "were", "has", "have", "had", "do", "does", "did",
}


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    m = _TAIL.match(text.strip())
    if not m:
        return []
    if m.group("ing").strip().lower().split()[0] in _SHALLOW:
        return []
    main = m.group("main").strip()
    ing = m.group("ing").strip()
    main_words = [word.lower() for word in re.findall(r"[A-Za-z']+", main)]
    tail_words = [word.lower() for word in re.findall(r"[A-Za-z']+", ing)]
    # A lone connective or a gerund subject with its own predicate is not a tail.
    if len(main_words) < 3 or main_words[0] in _OPENERS:
        return []
    if any(word in _FINITE for word in tail_words[1:]):
        return []
    stop = m.group(3) or "."
    relative = f"{main}, which is {ing}{stop}"
    separate = f"{main}. The result is {ing}{stop}"
    return [
        Candidate(text=relative, operation="participial", risk=1, detail="relative clause"),
        Candidate(text=separate, operation="participial", risk=2, detail="separate sentence"),
    ]
