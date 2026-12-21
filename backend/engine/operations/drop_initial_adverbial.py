"""Drop or move an initial adverbial clause.

`Because A, B` can become `B because A`. `While A, B` can become `B while A`
or `B, though A`, and a safe empty adverbial opener can be dropped. Preconditions:
comma-separated fronted clause, non-empty main clause, no protected span inside.
Never changes grammatical voice.
"""
from __future__ import annotations

import re

from backend.engine.operations.base import Candidate, Context

_FRONTED = re.compile(
    r"^(?P<marker>because|since|although|though|while|when|where|if|unless|until|before|after)\s+"
    r"(?P<lead>[^,]+?),\s+(?P<main>.+?)([.!?])?$",
    re.IGNORECASE,
)
_EMPTY_OPENERS = re.compile(
    r"^(?:additionally|moreover|furthermore|interestingly|notably|importantly|crucially|essentially|ultimately|overall|in today'?s [a-z\s]+,)\s*,?\s*",
    re.IGNORECASE,
)

RISK = 1


def apply(text: str, context: Context | None = None) -> list[Candidate]:
    value = text.strip()
    out: list[Candidate] = []

    cleaned = _EMPTY_OPENERS.sub("", value).strip()
    if cleaned and cleaned != value:
        out.append(Candidate(text=cleaned, operation="drop_initial_adverbial", risk=0, detail="empty opener dropped"))

    match = _FRONTED.match(value.rstrip(".!?"))
    if match:
        marker = match.group("marker").lower()
        lead = match.group("lead").strip()
        main = match.group("main").strip()
        stop = match.group(4) or "."
        if (
            len(lead.split()) >= 2
            and len(main.split()) >= 2
            and "[PHRASIA_PROTECT_" not in lead
            and main.split()[0].lower() not in {
                "which", "who", "whom", "whose", "that", "where", "when",
                "because", "since", "although", "though", "while", "if",
                "unless", "until", "before", "after",
            }
        ):
            # `because` moves to the main clause; `while/although/though` keeps a contrast marker.
            if marker in {"because", "since"}:
                candidate = f"{main} {marker} {lead}{stop}"
            elif marker in {"while", "although", "though"}:
                candidate = f"{main} {marker} {lead}{stop}"
            else:
                candidate = f"{main} {marker} {lead}{stop}"
            out.append(Candidate(text=candidate, operation="move_initial_adverbial", risk=RISK, detail=f"fronted {marker} moved"))
            if marker in {"while", "although", "though"}:
                out.append(Candidate(text=f"{main}, though {lead}{stop}", operation="move_initial_adverbial", risk=RISK, detail="contrast opener moved"))
    return out
