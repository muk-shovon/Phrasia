"""Diagnostic trace. No network, no model. Not used at runtime."""
from __future__ import annotations

import json
import sys
from collections import Counter
from typing import Any

from backend.engine import humanize, meaning, operations, validators
from backend.engine.operations.base import Context
from backend.engine.skill import scan as scanner
from backend.engine.skill.apply import _informal_hold, apply_skill

OPTS = {"replace_dashes": True, "straight_quotes": True}


def trace_sentence(sentence: str, *, options: dict[str, Any] | None = None) -> dict[str, Any]:
    opts = options or OPTS
    ungated = scanner.scan(sentence, opts, gated=False)
    gated = scanner.scan(sentence, opts, gated=True)
    weak_dropped = [t for t in ungated if t["strength"] == "weak" and t not in gated]
    informal = scanner.informal(sentence)
    informal_hold = _informal_hold(sentence, gated, opts)

    trace: list[dict[str, Any]] = []
    skill_out, skill_report = apply_skill(sentence, opts, trace=trace)
    # Record local gate info.
    trace.append({
        "operation": "gate", "accepted": bool(gated), "rejected_reason": None,
        "weak_signal_rule": bool(weak_dropped),
        "weak_signal_dropped": [t["id"] for t in weak_dropped],
        "informal": informal, "informal_hold": informal_hold,
        "gated": bool(gated),
    })

    # Every candidate operation from the local operation modules + validation.
    ctx = Context(tone="casual", locked_keywords=[])
    for cand in operations.candidates(sentence, ctx):
        ok, reasons = validators.validate(sentence, cand.text)
        meaning_ok, meaning_reasons = meaning.check(sentence, cand.text)
        new_tells = [t["id"] for t in scanner.scan(cand.text, opts, gated=False)]
        trace.append({
            "operation": cand.operation,
            "candidate": cand.text,
            "risk": cand.risk,
            "accepted": ok and meaning_ok,
            "rejected_reason": (",".join(reasons) if reasons else (",".join(meaning_reasons) if meaning_reasons else None)),
            "validator_reasons": reasons,
            "meaning_reasons": meaning_reasons,
            "new_tells": new_tells,
        })

    rewritten = humanize.rewrite(
        sentence, tone="casual", strength="heavy", intensity="ninja", variation=11, clean_invisible=True,
    )["text"]
    return {
        "sentence": sentence,
        "tells_found": [{"id": t["id"], "name": t["name"], "section": t["section"],
                         "tier": t["tier"], "strength": t["strength"], "span": t["span"]} for t in ungated],
        "tells_gated": [t["id"] for t in gated],
        "gate": {"informal": informal, "informal_hold": informal_hold,
                 "weak_dropped": [t["id"] for t in weak_dropped]},
        "candidates_tried": trace,
        "apply_skill_output": skill_out,
        "apply_skill_report": {"found": skill_report["found"], "fixed": skill_report["fixed"],
                               "survived": skill_report["survived"], "reason": skill_report["reason"]},
        "humanize_output": rewritten,
        "validators_details": validators.details(sentence, rewritten),
        "changed": rewritten.strip() != sentence.strip(),
    }


def trace(text: str, *, options: dict[str, Any] | None = None) -> dict[str, Any]:
    from backend.engine import sentences

    units = sentences.texts(text)
    rows = [trace_sentence(s, options=options) for s in units]
    reasons = Counter()
    for row in rows:
        for cand in row["candidates_tried"]:
            if not cand.get("accepted"):
                reasons[str(cand.get("rejected_reason") or "rejected")] += 1
    return {"sentences": rows, "top_reject_reasons": reasons.most_common(20)}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print('usage: python -m backend.engine.trace "<text>"', file=sys.stderr)
        return 2
    print(json.dumps(trace(" ".join(args)), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
