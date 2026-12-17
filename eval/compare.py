"""Compare two eval runs with paired bootstrap confidence intervals.

    python -m eval.compare runs/baseline runs/after

Rows are paired by prompt id. The delta is ``after - before``; the interval
comes from resampling those paired differences, so prompts that are hard for
both runs cancel out instead of inflating the noise.

Direction is a reading aid, not a verdict: the harness measures, the reviewer
decides whether a change is an improvement.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path
from statistics import mean
from typing import Any

from eval.config import load_config
from eval.scoring import _flat_metrics, percentile

# (key, label, direction) where direction is "lower", "higher" or "context".
METRICS: list[tuple[str, str, str]] = [
    ("hard_violation", "Hard-violation rate", "lower"),
    ("soft_violation", "Soft-violation rate", "lower"),
    ("fact_recall", "Fact recall", "higher"),
    ("fact_precision", "Fact precision", "higher"),
    ("proxy_pass", "Local proxy pass rate", "higher"),
    ("style_p_ai", "Style signal p(AI) on source", "context"),
    ("unchanged", "Unchanged rate", "lower"),
    ("changed_share", "Changed word share", "context"),
    ("sentence_changed_rate", "Changed sentence share", "context"),
    ("grammar_error_delta", "Grammar error delta", "lower"),
    ("readability_delta", "Readability delta", "context"),
    ("perplexity_delta", "Perplexity delta", "lower"),
    ("fallback", "Fallback rate", "lower"),
    ("repair", "Repair rate", "context"),
    ("error", "Error rate", "lower"),
]


def load_rows(run_dir: str | Path) -> dict[str, dict[str, Any]]:
    path = Path(run_dir)
    file = path / "results.jsonl" if path.is_dir() else path
    if not file.is_file():
        raise FileNotFoundError(f"results.jsonl not found: {file}")
    rows: dict[str, dict[str, Any]] = {}
    with file.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            rows[str(row["id"])] = row
    if not rows:
        raise ValueError(f"no rows in {file}")
    return rows


def _as_number(value: object, *, binary: bool = False) -> float | None:
    if value is None or isinstance(value, bool):
        if binary and isinstance(value, bool):
            return 1.0 if value else 0.0
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _paired(
    before: list[float | None],
    after: list[float | None],
    *,
    iterations: int,
    confidence: float,
    seed: int,
) -> dict[str, Any]:
    pairs = [
        (left, right)
        for left, right in zip(before, after)
        if left is not None and right is not None
    ]
    if not pairs:
        return {"n": 0, "before": None, "after": None, "delta": None, "ci_low": None, "ci_high": None}
    diffs = [right - left for left, right in pairs]
    before_values = [left for left, _ in pairs]
    after_values = [right for _, right in pairs]
    point = mean(diffs)
    if len(diffs) == 1:
        low = high = point
    else:
        rng = random.Random(seed)
        samples: list[float] = []
        for _ in range(max(100, iterations)):
            sample = [diffs[rng.randrange(len(diffs))] for _ in range(len(diffs))]
            samples.append(mean(sample))
        alpha = (1.0 - confidence) / 2.0
        low = percentile(samples, alpha)
        high = percentile(samples, 1.0 - alpha)
    return {
        "n": len(pairs),
        "before": round(mean(before_values), 4),
        "after": round(mean(after_values), 4),
        "delta": round(point, 4),
        "ci_low": round(low, 4) if low is not None else None,
        "ci_high": round(high, 4) if high is not None else None,
    }


def compare(
    before_rows: dict[str, dict[str, Any]],
    after_rows: dict[str, dict[str, Any]],
    *,
    iterations: int = 1000,
    confidence: float = 0.95,
    seed: int = 12345,
) -> dict[str, Any]:
    common = sorted(set(before_rows) & set(after_rows))
    if not common:
        raise ValueError("the two runs share no prompt ids")
    before_flat = [_flat_metrics(before_rows[entry_id]) for entry_id in common]
    after_flat = [_flat_metrics(after_rows[entry_id]) for entry_id in common]

    results: list[dict[str, Any]] = []
    for key, label, direction in METRICS:
        binary = key in {
            "hard_violation",
            "soft_violation",
            "proxy_pass",
            "unchanged",
            "fallback",
            "repair",
            "error",
        }
        before = [_as_number(item.get(key), binary=binary) for item in before_flat]
        after = [_as_number(item.get(key), binary=binary) for item in after_flat]
        block = _paired(
            before,
            after,
            iterations=iterations,
            confidence=confidence,
            seed=seed,
        )
        block.update({"key": key, "label": label, "direction": direction, "binary": binary})
        results.append(block)

    before_latency = [value for row in before_flat if (value := _as_number(row.get("latency_ms"))) is not None]
    after_latency = [value for row in after_flat if (value := _as_number(row.get("latency_ms"))) is not None]
    latency = {
        "before_p50": percentile(before_latency, 0.5),
        "after_p50": percentile(after_latency, 0.5),
        "before_p95": percentile(before_latency, 0.95),
        "after_p95": percentile(after_latency, 0.95),
    }

    tokens_before = sum(
        value for row in before_flat if (value := _as_number(row.get("tokens"))) is not None
    )
    tokens_after = sum(
        value for row in after_flat if (value := _as_number(row.get("tokens"))) is not None
    )
    tracked_before = any(row.get("tokens") is not None for row in before_flat)
    tracked_after = any(row.get("tokens") is not None for row in after_flat)

    return {
        "ids": common,
        "n": len(common),
        "metrics": results,
        "latency": latency,
        "tokens": {
            "before": tokens_before if tracked_before else None,
            "after": tokens_after if tracked_after else None,
        },
    }


def _fmt(value: object, digits: int = 3) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def markdown(report: dict[str, Any], before_label: str, after_label: str) -> str:
    lines = [
        "# Run comparison",
        "",
        f"- Before: `{before_label}`",
        f"- After: `{after_label}`",
        f"- Paired prompts: {report['n']}",
        "- Delta is `after - before` with a paired bootstrap 95% CI.",
        "",
        "| Metric | Before | After | Delta | 95% CI | Better |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for block in report["metrics"]:
        ci = (
            f"[{_fmt(block['ci_low'])}, {_fmt(block['ci_high'])}]"
            if block["ci_low"] is not None
            else "—"
        )
        lines.append(
            f"| {block['label']} | {_fmt(block['before'])} | {_fmt(block['after'])} | "
            f"{_fmt(block['delta'])} | {ci} | {block['direction']} |"
        )
    latency = report["latency"]
    lines.extend(
        [
            "",
            "## Latency",
            "",
            "| Run | p50 ms | p95 ms |",
            "| --- | ---: | ---: |",
            f"| Before | {_fmt(latency['before_p50'])} | {_fmt(latency['before_p95'])} |",
            f"| After | {_fmt(latency['after_p50'])} | {_fmt(latency['after_p95'])} |",
            "",
            "## Tokens",
            "",
            f"- Before: {_fmt(report['tokens']['before'])}",
            f"- After: {_fmt(report['tokens']['after'])}",
            "",
            "A null token value means the provider reported no usage (local mode "
            "or missing usage), not zero tokens.",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare two eval runs.")
    parser.add_argument("before")
    parser.add_argument("after")
    parser.add_argument("--config", default="configs/baseline.yaml")
    parser.add_argument("--out", default=None, help="Write markdown here")
    parser.add_argument("--iterations", type=int, default=None)
    parser.add_argument("--confidence", type=float, default=None)
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args(argv)

    config = load_config(args.config)
    bootstrap = config.get("metrics", {}).get("bootstrap", {})
    iterations = args.iterations or int(bootstrap.get("iterations", 1000))
    confidence = args.confidence or float(bootstrap.get("confidence", 0.95))
    seed = args.seed if args.seed is not None else int(config["run"]["seed"])

    try:
        before = load_rows(args.before)
        after = load_rows(args.after)
        report = compare(
            before,
            after,
            iterations=iterations,
            confidence=confidence,
            seed=seed,
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    text = markdown(report, args.before, args.after)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"wrote {out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
