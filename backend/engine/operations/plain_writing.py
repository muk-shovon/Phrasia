"""Plain-writing: short plain words, contractions, drop transition fluff."""
from __future__ import annotations

import re

from backend.engine.operations.base import Candidate, Context

_FLUFF = re.compile(r"\b(furthermore|moreover|additionally|in conclusion|it is important to note|it is worth noting)[,]?\s*", re.I)
_CONTRACT = [(r"\bis not\b", "isn't"), (r"\bare not\b", "aren't"), (r"\bdo not\b", "don't"), (r"\bdoes not\b", "doesn't"), (r"\bwas not\b", "wasn't"), (r"\bwere not\b", "weren't"), (r"\bcan not\b", "can't"), (r"\bcannot\b", "can't"), (r"\bwill not\b", "won't"), (r"\bit is\b", "it's"), (r"\bthat is\b", "that's")]


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    out: list[Candidate] = []
    candidate = _FLUFF.sub("", text).strip()
    candidate = re.sub(r"\s{2,}", " ", candidate)
    if candidate != text:
        out.append(Candidate(text=candidate, operation="plain_writing", risk=0, detail="transition fluff"))
    if (context is None or context.tone != "academic"):
        c2 = text
        for pat, rep in _CONTRACT:
            c2 = re.sub(pat, rep, c2, flags=re.I)
        if c2 != text:
            out.append(Candidate(text=c2, operation="plain_writing", risk=1, detail="contraction"))
    return out
