"""Opener change: replace stock openers; never repeat openers."""
from __future__ import annotations

import re

from backend.engine.operations.base import Candidate, Context

_STOCK = re.compile(r"^(?:historically|today|overall|additionally|moreover|furthermore|ultimately|in conclusion|furthermore|in summary|to summarize)[,:]?\s+", re.I)


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    stripped = _STOCK.sub("", text).strip()
    if stripped != text:
        return [Candidate(text=stripped, operation="opening", risk=1, detail="stock opener removed")]
    return []
