"""Keep a sentence nearly unchanged."""
from __future__ import annotations

from backend.engine.operations.base import Candidate, Context


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    return [Candidate(text=text, operation="keep", risk=0, detail="nearly unchanged")]
