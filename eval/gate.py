"""Regression gate for eval runs.

Absolute mode (CI smoke) enforces the thresholds in the config. Relative mode
also compares against a reference run directory and fails when a metric moves
the wrong way by more than the configured allowance.

    python -m eval.gate --config configs/smoke.yaml --current runs/smoke --absolute-only
    python -m eval.gate --config configs/baseline.yaml --current runs/after --baseline runs/baseline

Exit code 0 means every enabled check passed; 1 means at least one failed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from eval.config import load_config


def load_summary(path: str | Path) -> dict[str, Any]:
    file = Path(path)
    if file.is_dir():
        file = file / "summary.json"
    if not file.is_file():
        raise FileNotFoundError(f"summary.json not found: {file}")
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "metrics" not in data:
        raise ValueError(f"not an eval summary: {file}")
    return data


def _value(summary: dict[str, Any], name: str) -> float | None:
    block = summary.get("metrics", {}).get(name) or {}
    value = block.get("value")
    return float(value) if value is not None else None


def _check(
    name: str,
    current: float | None,
    limit: float,
    *,
    rule: str,
) -> dict[str, Any]:
    if current is None:
        return {
            "name": name,
            "passed": True,
            "skipped": True,
            "detail": "metric is null; nothing to compare",
        }
    if rule == "max":
        passed = current <= limit
        detail = f"{current:.4f} <= {limit:.4f}"
    else:
        passed = current >= limit
        detail = f"{current:.4f} >= {limit:.4f}"
    return {
        "name": name,
        "passed": passed,
        "skipped": False,
        "current": current,
        "limit": limit,
        "detail": detail,
    }


def evaluate(
    current: dict[str, Any],
    config: dict[str, Any],
    *,
    baseline: dict[str, Any] | None = None,
) -> dict[str, Any]:
    gate = config.get("gate", {})
    checks: list[dict[str, Any]] = []

    # Absolute limits.
    absolute = (
        ("hard_violation_rate", gate.get("max_hard_violation_rate"), "max"),
        ("soft_violation_rate", gate.get("max_soft_violation_rate"), "max"),
        ("fact_recall", gate.get("min_fact_recall"), "min"),
        ("error_rate", gate.get("max_error_rate"), "max"),
    )
    for name, limit, rule in absolute:
        if limit is None:
            continue
        checks.append(_check(name, _value(current, name), float(limit), rule=rule))

    # Relative movement against a reference run.
    if baseline is not None:
        relative = (
            (
                "hard_violation_rate",
                gate.get("max_hard_violation_increase"),
                "max_allowed_increase",
            ),
            (
                "soft_violation_rate",
                gate.get("max_soft_violation_increase"),
                "max_allowed_increase",
            ),
            (
                "error_rate",
                gate.get("max_error_increase"),
                "max_allowed_increase",
            ),
            (
                "grammar_error_delta",
                gate.get("max_grammar_error_delta_increase"),
                "max_allowed_increase",
            ),
            (
                "fact_recall",
                gate.get("min_fact_recall_delta"),
                "min_allowed_delta",
            ),
        )
        for name, allowance, rule in relative:
            if allowance is None:
                continue
            before = _value(baseline, name)
            after = _value(current, name)
            if before is None or after is None:
                checks.append(
                    {
                        "name": f"{name}_change",
                        "passed": True,
                        "skipped": True,
                        "detail": "metric is null in one run",
                    }
                )
                continue
            delta = after - before
            if rule == "max_allowed_increase":
                passed = delta <= float(allowance)
                detail = f"delta {delta:+.4f} <= {float(allowance):+.4f}"
            else:
                passed = delta >= float(allowance)
                detail = f"delta {delta:+.4f} >= {float(allowance):+.4f}"
            checks.append(
                {
                    "name": f"{name}_change",
                    "passed": passed,
                    "skipped": False,
                    "delta": round(delta, 4),
                    "allowed": float(allowance),
                    "detail": detail,
                }
            )

    failed = [check for check in checks if not check["passed"]]
    return {
        "passed": not failed,
        "checks": checks,
        "failed": [check["name"] for check in failed],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check eval results against gate thresholds.")
    parser.add_argument("--config", default="configs/smoke.yaml")
    parser.add_argument("--current", required=True, help="Run directory or summary.json")
    parser.add_argument("--baseline", default=None, help="Reference run for relative checks")
    parser.add_argument(
        "--absolute-only",
        action="store_true",
        help="Ignore baseline movement even when --baseline is given",
    )
    args = parser.parse_args(argv)

    config = load_config(args.config)
    try:
        current = load_summary(args.current)
        baseline = (
            load_summary(args.baseline)
            if args.baseline and not args.absolute_only
            else None
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    report = evaluate(current, config, baseline=baseline)
    label = str(current.get("meta", {}).get("label") or args.current)
    print(f"gate: {label}")
    for check in report["checks"]:
        status = "skip" if check.get("skipped") else ("pass" if check["passed"] else "FAIL")
        print(f"  [{status}] {check['name']}: {check['detail']}")
    if not report["passed"]:
        print("gate failed: " + ", ".join(report["failed"]), file=sys.stderr)
        return 1
    print("gate passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
