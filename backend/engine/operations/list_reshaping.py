"""Break forced triads; never drop an item.

The legacy ``list`` operation keeps its name but uses the guarded triad
reshape so an appositive plus its predicate cannot be mistaken for a list.
"""
from __future__ import annotations

from backend.engine.operations.base import Candidate, Context
from backend.engine.operations.triad_reshape import apply as guarded_apply


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    candidates = guarded_apply(text, context)
    return [
        Candidate(
            text=candidate.text,
            operation="list",
            risk=candidate.risk,
            detail=candidate.detail,
        )
        for candidate in candidates
    ]
