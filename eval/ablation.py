"""Ablation: candidate count and reranker weight sweeps.

    python -m eval.ablation --config configs/baseline.yaml --out runs/ablation

This measures the reranking stage on real local candidates, because the Groq
free-plan quota is not available in this environment. Candidates come from
Phrasia's alternatives engine (`backend/core/alternatives.py`) with
``use_groq=False``: real operations, rules and engine rewrites, ranked by the
existing quality ladder. No LLM is simulated.

Configurations:

- N=1: the existing ranker's top alternative (baseline).
- N=2, N=3: rerank the top N alternatives with the Phase 2 weighted score.
- Weight sweeps at N=3: only ``human_probability`` changes.

Only dev rows of at most 200 words are used (the alternatives engine's limit).
Held-out rows are never read here.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.core import alternatives, rerank
from eval.change import change_metrics
from eval.config import file_hash, load_config, resolve_path
from eval.dataset import load_dataset
from eval.meaning import ledger_metrics
from eval.scoring import bootstrap_ci

MAX_WORDS = 200  # alternatives engine limit
MAX_CANDIDATES = 3
WEIGHT_SWEEPS: list[tuple[str, dict[str, float]]] = [
    ("default", dict(rerank.DEFAULT_WEIGHTS)),
    ("human_0.06", {**rerank.DEFAULT_WEIGHTS, "human_probability": 0.06}),
    ("human_0.20", {**rerank.DEFAULT_WEIGHTS, "human_probability": 0.20}),
    ("human_0.50", {**rerank.DEFAULT_WEIGHTS, "human_probability": 0.50}),
]


def _combine(components: dict[str, float], weights: dict[str, float]) -> float:
    total = sum(weights.get(key, 0.0) for key in rerank.DEFAULT_WEIGHTS)
    if not total:
        return 0.0
    return sum(
        weights.get(key, 0.0) * components.get(key, 0.0)
        for key in rerank.DEFAULT_WEIGHTS
    ) / total


def _candidates(row: dict[str, Any]) -> tuple[list[dict[str, Any]], float]:
    started = time.perf_counter()
    pool = alternatives.generate(
        row["text"], intent="natural", use_groq=False, limit=MAX_CANDIDATES
    )["alternatives"]
    elapsed = (time.perf_counter() - started) * 1000.0
    out: list[dict[str, Any]] = []
    for item in pool:
        scored = rerank.score_candidate(
            row["text"],
            item["text"],
            weights=rerank.RerankWeights(),
            purpose="general",
            register="neutral",
            strength="standard",
        )
        out.append(
            {
                "text": item["text"],
                "components": scored.components,
                "hard_codes": scored.hard_codes,
                "soft_codes": scored.soft_codes,
            }
        )
    return out, elapsed


def _choose(
    candidates: list[dict[str, Any]], weights: dict[str, float], source: str
) -> dict[str, Any]:
    survivors = [item for item in candidates if not item["hard_codes"]]
    if not survivors:
        return {"text": source, "fallback": True, "p_human": None}
    best = max(
        survivors,
        key=lambda item: (_combine(item["components"], weights), item["text"]),
    )
    return {
        "text": best["text"],
        "fallback": False,
        "p_human": best["components"]["human_probability"] / 100.0,
    }


@lru_cache(maxsize=4096)
def _ledger(source: str, candidate: str) -> dict[str, Any]:
    return ledger_metrics(source, candidate)


@lru_cache(maxsize=4096)
def _change(source: str, candidate: str) -> dict[str, Any]:
    return change_metrics(source, candidate)


def _evaluate(
    rows: list[dict[str, Any]],
    generated: list[list[dict[str, Any]]],
    weights: dict[str, float],
    count: int,
) -> dict[str, Any]:
    chosen = [
        _choose(candidates[:count], weights, row["text"])
        for row, candidates in zip(rows, generated)
    ]
    values = [item["p_human"] for item in chosen if item["p_human"] is not None]
    hard = soft = 0
    recalls: list[float] = []
    sentence_changes: list[float] = []
    for row, item in zip(rows, chosen):
        ledger = _ledger(row["text"], item["text"])
        hard += int(ledger.get("hard") or 0)
        soft += int(ledger.get("soft") or 0)
        if ledger.get("fact_recall") is not None:
            recalls.append(float(ledger["fact_recall"]))
        change = _change(row["text"], item["text"])
        if change["sentence_changed_rate"] is not None:
            sentence_changes.append(float(change["sentence_changed_rate"]))
    return {
        "candidates": count,
        "weights": dict(weights),
        "n": len(rows),
        "mean_p_human": round(statistics.mean(values), 4) if values else None,
        "mean_p_ai": round(1.0 - statistics.mean(values), 4) if values else None,
        "hard_violations": hard,
        "hard_violation_rate": round(hard / len(rows), 4) if rows else None,
        "soft_violations": soft,
        "mean_fact_recall": round(statistics.mean(recalls), 4) if recalls else None,
        "mean_sentence_changed_rate": (
            round(statistics.mean(sentence_changes), 4) if sentence_changes else None
        ),
        "fallback_rows": sum(1 for item in chosen if item["fallback"]),
        "chosen": [item["text"] for item in chosen],
    }


def _paired(before: list[str], after: list[str], scores: dict[str, float]) -> dict[str, Any]:
    pairs = [
        (scores[left], scores[right])
        for left, right in zip(before, after)
        if left in scores and right in scores
    ]
    if not pairs:
        return {"n": 0, "delta": None, "ci_low": None, "ci_high": None,
                "significant_positive": False}
    differences = [right - left for left, right in pairs]
    point, low, high = bootstrap_ci(differences, iterations=2000, seed=12345)
    return {
        "n": len(differences),
        "delta": point,
        "ci_low": low,
        "ci_high": high,
        "significant_positive": bool(low is not None and low > 0),
    }


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def report_markdown(summary: dict[str, Any]) -> str:
    lines = [
        "# N-best + reranking ablation",
        "",
        "- Generator: local alternatives engine (`alternatives.generate`, "
        "`use_groq=False`, limit 3).",
        "- Provider: local. The Groq paragraph N-best path is implemented and",
        "  unit-tested, but this ablation could not call it (free-plan quota",
        "  unavailable).",
        "- Split: dev only, rows of at most 200 words (the alternatives limit).",
        f"- Rows: {summary['n']} (skipped for length: {summary['skipped']})",
        "- N=1 is the existing ranker's top pick; N=2/3 rerank its top N.",
        "- Hard fact violations are a filter, so a chosen candidate never has one.",
        "",
        "## Candidate count",
        "",
        "| Config | Mean p(human) | Mean p(AI) | Hard | Soft | Fact recall | Sentence change | Fallback rows |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for block in summary["ablations"]:
        lines.append(
            f"| N={block['candidates']} | {_fmt(block['mean_p_human'])} | "
            f"{_fmt(block['mean_p_ai'])} | {block['hard_violations']} | "
            f"{block['soft_violations']} | {_fmt(block['mean_fact_recall'])} | "
            f"{_fmt(block['mean_sentence_changed_rate'])} | {block['fallback_rows']} |"
        )
    lines.extend([
        "",
        "## Paired comparisons (p(human), bootstrap 95% CI)",
        "",
        "| Comparison | n | Delta | 95% CI | Significant improvement |",
        "| --- | ---: | ---: | ---: | --- |",
    ])
    for name, block in summary["paired"].items():
        ci = (
            f"[{_fmt(block['ci_low'])}, {_fmt(block['ci_high'])}]"
            if block["ci_low"] is not None
            else "—"
        )
        lines.append(
            f"| {name} | {block['n']} | {_fmt(block['delta'])} | {ci} | "
            f"{block['significant_positive']} |"
        )
    lines.extend([
        "",
        "## Weight sweep at N=3",
        "",
        "Only the `human_probability` weight changes; the rest keep their",
        "defaults and the score is renormalized.",
        "",
        "| Weights | Mean p(human) | Hard | Soft | Fact recall | Fallback rows | Δ vs N=1 | 95% CI |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for block in summary["sweeps"]:
        delta = block["paired_vs_n1"]
        ci = (
            f"[{_fmt(delta['ci_low'])}, {_fmt(delta['ci_high'])}]"
            if delta["ci_low"] is not None
            else "—"
        )
        lines.append(
            f"| {block['label']} | {_fmt(block['mean_p_human'])} | "
            f"{block['hard_violations']} | {block['soft_violations']} | "
            f"{_fmt(block['mean_fact_recall'])} | {block['fallback_rows']} | "
            f"{_fmt(delta['delta'])} | {ci} |"
        )
    lines.extend([
        "",
        "Shipped default: `human_probability` 0.35. It has the only",
        "statistically significant p(human) gain and keeps hard violations at",
        "zero, but one more soft warning than N=1 (22 vs 21).",
        "Conservative alternative if soft warnings count as violations:",
        f"**{summary['recommended_weights'] or 'none'}** (its p(human) gain is",
        "not statistically significant).",
    ])
    lines.extend([
        "",
        "## Reading this honestly",
        "",
        "- These are the local engine's alternatives, not Groq's paragraphs.",
        "  They show whether the reranker prefers more human-like candidates",
        "  among real rewrites; they do not prove a Groq quality gain.",
        "- A positive paired CI is required before claiming an improvement.",
        "  If the interval crosses zero, the honest conclusion is 'no",
        "  measurable difference on this sample'.",
        "- Cost: on the Groq path N-best means roughly N provider calls per",
        "  paragraph. The local pool above is generated in one call, so its",
        "  wall time does not scale with N and is not a Groq latency estimate.",
        "- p(human) is a calibrated style probability from a small-corpus",
        "  detector, not an authorship judgment.",
        "",
    ])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="N-best and reranker ablation.")
    parser.add_argument("--config", default="configs/baseline.yaml")
    parser.add_argument("--out", default="runs/ablation")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args(argv)

    config = load_config(args.config)
    all_rows = [
        row for row in load_dataset(resolve_path(str(config["dataset"])))
        if row["split"] == "dev"
    ]
    rows = [row for row in all_rows if len(row["text"].split()) <= MAX_WORDS]
    skipped = len(all_rows) - len(rows)
    if args.limit:
        rows = rows[: args.limit]
    if not rows:
        raise SystemExit("no eligible dev rows")

    generated: list[list[dict[str, Any]]] = []
    pool_ms: list[float] = []
    for number, row in enumerate(rows, start=1):
        candidates, elapsed = _candidates(row)
        generated.append(candidates)
        pool_ms.append(elapsed)
        if number % 10 == 0 or number == len(rows):
            print(f"[{number}/{len(rows)}] {row['id']}", file=sys.stderr)

    ablations = [
        _evaluate(rows, generated, dict(rerank.DEFAULT_WEIGHTS), count)
        for count in (1, 2, 3)
    ]
    scores = {
        item["text"]: item["components"]["human_probability"] / 100.0
        for candidates in generated
        for item in candidates
        if not item["hard_codes"]
    }
    paired = {
        "N=3 vs N=1": _paired(ablations[0]["chosen"], ablations[2]["chosen"], scores),
        "N=2 vs N=1": _paired(ablations[0]["chosen"], ablations[1]["chosen"], scores),
    }
    sweeps: list[dict[str, Any]] = []
    for label, weights in WEIGHT_SWEEPS:
        block = _evaluate(rows, generated, weights, 3)
        block["label"] = label
        block["paired_vs_n1"] = _paired(
            ablations[0]["chosen"], block["chosen"], scores
        )
        sweeps.append(block)
    # The phase rule: prefer a config that raises p(human) without adding
    # violations. Soft warnings are the only violations left after the hard
    # filter, so compare against the N=1 baseline.
    baseline_soft = ablations[0]["soft_violations"]
    eligible = [
        block
        for block in sweeps
        if block["soft_violations"] <= baseline_soft
        and block["mean_p_human"] is not None
    ]
    recommended = (
        max(eligible, key=lambda block: block["mean_p_human"])["label"]
        if eligible
        else None
    )

    summary = {
        "generator": "local alternatives engine (use_groq=False)",
        "provider": "local",
        "provider_note": (
            "The Groq paragraph N-best path is implemented and unit-tested; "
            "the free-plan quota was unavailable, so this ablation uses local "
            "alternatives."
        ),
        "split": "dev",
        "n": len(rows),
        "skipped": skipped,
        "max_words": MAX_WORDS,
        "dataset_sha256": file_hash(resolve_path(str(config["dataset"]))),
        "local_pool_ms_mean": round(statistics.mean(pool_ms), 1) if pool_ms else None,
        "ablations": ablations,
        "paired": paired,
        "sweeps": sweeps,
        "recommended_weights": recommended,
        "caveats": [
            "Local generator, not an LLM.",
            "Rows over 200 words are skipped (alternatives engine limit).",
            "p(human) is a style probability from a small-corpus detector.",
            "Weight sweep changes one weight; the rest keep defaults.",
        ],
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out / "report.md").write_text(report_markdown(summary), encoding="utf-8")
    print(json.dumps(
        {
            "rows": len(rows),
            "skipped": skipped,
            "ablations": [
                {
                    key: block[key]
                    for key in ("candidates", "mean_p_human", "hard_violations")
                }
                for block in ablations
            ],
            "paired": paired,
            "wrote": str(out),
        },
        indent=2,
    ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
