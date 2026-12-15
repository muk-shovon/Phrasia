"""Planner + audit loop. Assigns different operations to neighbours.

Legacy path: production humanizing uses engine/humanize.py (rules +
ranker + structural operations), not this planner. Kept for tests and
possible reuse in sentence alternatives; do not delete without checking
test_planner and the operations registry coverage.
"""
from __future__ import annotations

import hashlib
from typing import Any

from backend.engine import meaning, operations, proxy, sentences
from backend.engine.operations.base import Context
from backend.engine.skill import scan as skill_scan

MODE_ROUNDS = {"basic": 1, "aggressive": 2, "enhanced": 3, "ninja": 4}
CHANGE_FLOOR = {"basic": 15, "aggressive": 30, "enhanced": 45, "ninja": 55}
TARGET_CV = {"basic": 0.45, "aggressive": 0.55, "enhanced": 0.65, "ninja": 0.65}
OPS = ["generic", "synonym", "clause", "appositive", "participial", "split", "merge", "list", "opening", "plain_writing", "cut_empty_filler", "repeated_opening", "shallow_ing", "keep"]


def _seed(text: str, seed: int, index: int) -> int:
    return int(hashlib.sha256(f"{seed}:{index}:{text}".encode("utf-8")).hexdigest()[:8], 16)


def assign_operations(
    texts: list[str],
    *,
    mode: str = "basic",
    seed: int = 12345,
    keep_unchanged_percent: float = 20.0,
    locked_keywords: list[str] | None = None,
) -> list[str]:
    """Give neighbouring sentences different operations."""
    locked = locked_keywords or []
    assigned: list[str] = []
    previous = ""
    keep_every = max(1, round(100 / max(keep_unchanged_percent, 1))) if keep_unchanged_percent > 0 else 10**9
    for index, text in enumerate(texts):
        value = text.strip()
        if not value:
            assigned.append("keep"); previous = ""; continue
        if any(kw.lower() in value.lower() for kw in locked if kw):
            assigned.append("keep"); previous = "keep"; continue
        if len(value.split()) <= 5:
            assigned.append("keep"); previous = "keep"; continue
        if index % keep_every == 0:
            assigned.append("keep"); previous = "keep"; continue
        # choose an operation different from previous
        die = _seed(value, seed, index) % len(OPS)
        op = OPS[die]
        if op == "keep":
            op = OPS[(die + 1) % len(OPS)]
        if op == previous:
            op = OPS[(die + 2) % len(OPS)]
        assigned.append(op); previous = op
    return assigned


def rewrite_sentencewise(
    text: str,
    *,
    options: dict[str, Any],
    mode: str = "basic",
    tone: str = "casual",
    seed: int = 12345,
    keep_unchanged_percent: float = 20.0,
    locked_keywords: list[str] | None = None,
    max_rounds: int | None = None,
    target_score: float = 1.0,
    skip_extra_rounds_if_clean: bool = True,
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """Per-sentence rewrite with audit loop. No network, no model."""
    locked = locked_keywords or []
    paragraphs = (text or "").split("\n\n")
    out_paragraphs: list[str] = []
    report: list[dict[str, Any]] = []
    for paragraph in paragraphs:
        units = sentences.texts(paragraph)
        ops = assign_operations(units, mode=mode, seed=seed, keep_unchanged_percent=keep_unchanged_percent, locked_keywords=locked)
        rebuilt: list[str] = []
        for i, unit in enumerate(units):
            op = ops[i] if i < len(ops) else "keep"
            if op == "keep":
                rebuilt.append(unit); report.append({"original": unit, "final": unit, "operation": "keep", "validator": "passed", "remaining_flags": []}); continue
            ctx = Context(
                previous=units[i - 1] if i > 0 else "",
                following=units[i + 1] if i + 1 < len(units) else "",
                next_core=units[i + 1] if i + 1 < len(units) else "",
                locked_keywords=locked, tone=tone, seed=str(seed + i),
            )
            candidates = operations.apply_operation(op, unit, ctx) + operations.candidates(unit, ctx)
            best = unit; best_score = proxy.sentence_score(unit, options); best_op = "keep"
            for cand in candidates:
                ok, reasons = meaning.check(unit, cand.text, locked_keywords=locked)
                if not ok:
                    continue
                score = proxy.sentence_score(cand.text, options)
                if score + 0.01 < best_score:
                    best = cand.text; best_score = score; best_op = cand.operation
            rebuilt.append(best)
            remaining = [t["id"] for t in skill_scan.scan(best, options, gated=False)]
            report.append({"original": unit, "final": best, "operation": best_op, "validator": "passed", "remaining_flags": remaining})
        out_paragraphs.append(" ".join(rebuilt))
    current = "\n\n".join(out_paragraphs)

    rounds = 1
    requested = max_rounds if max_rounds is not None else MODE_ROUNDS.get(mode, 1)
    before = proxy.score(text or "", options)
    while rounds < requested:
        after = proxy.score(current, options)
        if skip_extra_rounds_if_clean and after["score"] <= target_score:
            break
        flagged = [row for row in report if row["remaining_flags"]]
        if not flagged:
            break
        rounds += 1
        # Retry flagged sentences with a different operation; keep best.
        improved = current
        for row in flagged:
            old = row["final"]
            ctx = Context(locked_keywords=locked, tone=tone)
            for cand in operations.candidates(old, ctx):
                ok, _ = meaning.check(old, cand.text, locked_keywords=locked)
                if ok and proxy.sentence_score(cand.text, options) < proxy.sentence_score(old, options):
                    improved = improved.replace(old, cand.text, 1); row["final"] = cand.text; row["operation"] = cand.operation; break
        if improved == current:
            break
        current = improved
    after = proxy.score(current, options)
    meta = {"rounds": rounds, "rounds_requested": requested, "target_cv": TARGET_CV.get(mode, 0.45),
            "change_floor": CHANGE_FLOOR.get(mode, 15), "proxy_before": before["score"], "proxy_after": after["score"],
            "surviving_tells": sorted({t["id"] for t in skill_scan.scan(current, options, gated=False)})}
    return current, report, meta
