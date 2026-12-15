"""POS-aware risk-tagged synonym swap from the local table."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from backend.engine.operations.base import Candidate, Context


@lru_cache(maxsize=1)
def _table():
    path = Path(__file__).resolve().parents[1] / "data" / "words.json"
    try:
        import json
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    ctx = context or Context()
    out: list[Candidate] = []
    for entry in _table():
        word = str(entry.get("word", ""))
        replacement = str(entry.get("replacement", ""))
        if not word or not replacement or word.lower() == replacement.lower():
            continue
        pattern = r"(?<!\w)" + re.escape(word) + r"(?!\w)"
        if not re.search(pattern, text, re.IGNORECASE):
            continue
        if word.lower() in (k.lower() for k in ctx.locked_keywords):
            continue
        candidate = re.sub(pattern, replacement, text, count=1, flags=re.IGNORECASE)
        if candidate != text:
            out.append(Candidate(text=candidate, operation="synonym", risk=1, detail=word))
    return out
