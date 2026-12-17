"""How much a candidate actually changes the source.

The Groq path has its own changed-coverage gate in ``backend.core.ai``. Local
mode has no such gate, so the harness measures change independently:

- ``identical``: the two texts are the same after whitespace normalization.
- ``changed_share``: 1 - share of source word tokens retained (multiset).
- ``sentence_changed_rate``: share of source sentences that do not survive
  verbatim (word-only comparison) in the candidate.

These are descriptive edit measurements, not quality or authorship signals.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from backend.engine import sentences

_WORD = re.compile(r"[a-z0-9']+")


def _tokens(text: str) -> list[str]:
    return _WORD.findall((text or "").lower())


def change_metrics(source: str, candidate: str) -> dict[str, Any]:
    source_norm = " ".join((source or "").split())
    candidate_norm = " ".join((candidate or "").split())
    source_tokens = _tokens(source)
    candidate_counts = Counter(_tokens(candidate))
    retained = sum(
        min(count, candidate_counts[word]) for word, count in Counter(source_tokens).items()
    )
    changed_share = 1.0 - (retained / len(source_tokens)) if source_tokens else 0.0

    haystack = " " + " ".join(_tokens(candidate)) + " "
    total = 0
    changed = 0
    for unit in sentences.texts(source or ""):
        key = " ".join(_tokens(unit))
        if not key:
            continue
        total += 1
        if f" {key} " not in haystack:
            changed += 1

    return {
        "identical": source_norm == candidate_norm,
        "changed_share": round(changed_share, 4),
        "sentence_changed_rate": round(changed / total, 4) if total else None,
        "source_sentences": total,
    }
