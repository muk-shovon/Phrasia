"""Measure the edit-level scale: monotonicity and the meaning-safety curve.

    python -m eval.levels --config configs/baseline.yaml --limit 30 --out runs/levels

The provider is never mocked. With ``provider.mode=local`` Groq is explicitly
disabled and the deterministic engine runs. Every level is measured on the same
dev rows, so a higher level must produce more change without losing facts.

Outputs ``summary.json``, ``rows.jsonl`` and ``report.md`` under ``--out``. The
``recommended_shipped`` list is advisory: it comes from the measured meaning
damage and fact recall, not from the hand-written flags in
``configs/levels.yaml``. Levels 9-10 stay unshipped unless this run clears their
thresholds.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend import levels as level_table
from backend.engine import sentences as sentence_engine
from eval import provider
from eval.config import load_config, resolve_path, timestamp
from eval.dataset import load_dataset, select_rows
from eval.meaning import ledger_metrics
from eval.scoring import bootstrap_ci, percentile

_WORD = re.compile(r"[a-z0-9']+")
_RESTRUCTURE_TOLERANCE = 0.02
_TARGET_OVERSHOOT = 20.0


def _tokens(text: str) -> list[str]:
    return _WORD.findall((text or "").lower())


def substitution_rate(source: str, candidate: str) -> float:
    """Share of source tokens replaced by a different token (not insert/delete)."""
    left = _tokens(source)
    right = _tokens(candidate)
    if not left:
        return 0.0
    matcher = difflib.SequenceMatcher(a=left, b=right, autojunk=False)
    replaced = sum(
        i2 - i1
        for tag, i1, i2, _j1, _j2 in matcher.get_opcodes()
        if tag == "replace"
    )
    return round(replaced / len(left), 4)


def burstiness_cv(text: str) -> float | None:
    lengths = [len(item.split()) for item in sentence_engine.texts(text or "")]
    lengths = [value for value in lengths if value > 0]
    if len(lengths) < 2:
        return None
    mean = statistics.fmean(lengths)
    if mean <= 0:
        return None
    return round(statistics.pstdev(lengths) / mean, 4)


def structural_change_rate(result: dict[str, Any]) -> float:
    """Share of aligned sentences that gained/lost/reordered words.

    The engine's own ``restructured`` label marks almost every applied rule, so
    it cannot police the level target. This measures the output: a sentence is
    structurally edited only when the token alignment contains an insertion or
    deletion (a pure synonym swap is a ``replace``).
    """
    pairs = result["result"].get("alignment") or []
    total = 0
    changed = 0
    for pair in pairs:
        source_tokens = _tokens(str(pair.get("source_text") or ""))
        output_tokens = _tokens(str(pair.get("output_text") or ""))
        if not source_tokens:
            continue
        total += 1
        matcher = difflib.SequenceMatcher(a=source_tokens, b=output_tokens, autojunk=False)
        if any(
            tag in {"insert", "delete"} and (i2 > i1 or j2 > j1)
            for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        ):
            changed += 1
    return round(changed / total, 4) if total else 0.0


def _measure(row: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    output = str(result["result"].get("text", ""))
    summary = result["result"].get("summary") or {}
    total = int(summary.get("sentences_total", 0) or 0)
    restructured = int(summary.get("sentences_restructured", 0) or 0)
    meaning = ledger_metrics(str(row["text"]), output)
    recall = meaning.get("fact_recall")
    damage = None if recall is None else round(max(0.0, 1.0 - float(recall)), 4)
    hard = int(meaning.get("hard") or 0)
    soft = int(meaning.get("soft") or 0)
    return {
        "id": row["id"],
        "words": int(row.get("word_count") or len(str(row["text"]).split())),
        "output_words": len(output.split()),
        "restructured_rate": structural_change_rate(result),
        "engine_restructured_rate": round(restructured / total, 4) if total else 0.0,
        "substitution_rate": substitution_rate(str(row["text"]), output),
        "burstiness_cv": burstiness_cv(output),
        "change_share": round(
            1.0 - _retained_share(str(row["text"]), output), 4
        ),
        "fact_recall": recall,
        "meaning_damage": damage,
        "hard": hard,
        "soft": soft,
        "hard_codes": meaning.get("hard_codes") or [],
        "soft_codes": meaning.get("soft_codes") or [],
        "latency_ms": round(float(result.get("latency_ms") or 0.0), 1),
        "actual_mode": (result.get("provider") or {}).get("actual_mode", "rule"),
    }


def _retained_share(source: str, candidate: str) -> float:
    from collections import Counter

    left = Counter(_tokens(source))
    right = Counter(_tokens(candidate))
    total = sum(left.values())
    if not total:
        return 1.0
    return sum(min(count, right[word]) for word, count in left.items()) / total


def _mean(values: list[float]) -> float | None:
    return round(statistics.fmean(values), 4) if values else None


def _rate(rows: list[dict[str, Any]], key: str) -> float | None:
    if not rows:
        return None
    return round(sum(1 for row in rows if row.get(key)) / len(rows), 4)


def _aggregate(rows: list[dict[str, Any]], spec: level_table.LevelSpec,
               bootstrap: dict[str, Any]) -> dict[str, Any]:
    recalls = [float(r["fact_recall"]) for r in rows if r.get("fact_recall") is not None]
    damages = [float(r["meaning_damage"]) for r in rows if r.get("meaning_damage") is not None]
    restructured = [float(r["restructured_rate"]) for r in rows]
    substitutions = [float(r["substitution_rate"]) for r in rows]
    cvs = [float(r["burstiness_cv"]) for r in rows if r.get("burstiness_cv") is not None]
    iterations = int(bootstrap.get("iterations", 1000) or 1000)
    confidence = float(bootstrap.get("confidence", 0.95) or 0.95)
    damage_point, damage_low, damage_high = bootstrap_ci(
        damages, iterations=iterations, confidence=confidence, seed=12345
    ) if damages else (None, None, None)
    recall_point, recall_low, recall_high = bootstrap_ci(
        recalls, iterations=iterations, confidence=confidence, seed=12346
    ) if recalls else (None, None, None)
    hard_rate = _rate(rows, "hard")
    # A row with no checkable facts cannot lose one. It is excluded from the
    # recall/damage estimate instead of failing the level.
    facts_checked = len(recalls)
    fact_ok = recall_point is None or recall_point >= spec.min_fact_recall
    damage_ok = damage_point is None or damage_point <= spec.meaning_damage_threshold
    # Hard fact violations are discarded before reranking in the product; a
    # level that keeps producing them is not safe to ship even if aggregate
    # recall looks fine.
    hard_ok = hard_rate is None or hard_rate <= 0.10
    measured = _mean(restructured)
    target_ok = measured is None or measured <= spec.max_sentences_restructured_pct / 100 + _TARGET_OVERSHOOT / 100
    recommended = bool(fact_ok and damage_ok and hard_ok and target_ok)
    return {
        "level": spec.level,
        "label": spec.label,
        "configured_shipped": spec.shipped,
        "recommended_shipped": recommended,
        "recommendation": (
            "ship" if recommended
            else "; ".join(filter(None, [
                "" if fact_ok else "fact recall below minimum",
                "" if damage_ok else "meaning damage above threshold",
                "" if hard_ok else "hard violation rate above 10%",
                "" if target_ok else "restructure target overshot by >20 points",
            ]))
        ),
        "targets": {
            "max_sentences_restructured_pct": spec.max_sentences_restructured_pct,
            "lexical_substitution_rate": spec.lexical_substitution_rate,
            "clause_reordering": spec.clause_reordering,
            "burstiness_target_cv": spec.burstiness_target_cv,
            "meaning_damage_threshold": spec.meaning_damage_threshold,
            "min_fact_recall": spec.min_fact_recall,
        },
        "measured": {
            "restructured_rate": measured,
            "substitution_rate": _mean(substitutions),
            "burstiness_cv": _mean(cvs),
            "change_share": _mean([float(r["change_share"]) for r in rows]),
            "fact_recall": recall_point,
            "fact_recall_ci": [recall_low, recall_high],
            "facts_checked": facts_checked,
            "meaning_damage": damage_point,
            "meaning_damage_ci": [damage_low, damage_high],
            "hard_rate": hard_rate,
            "soft_rate": _rate(rows, "soft"),
            "latency_ms_p50": percentile([r["latency_ms"] for r in rows], 0.5),
            "latency_ms_p95": percentile([r["latency_ms"] for r in rows], 0.95),
            "rows": len(rows),
            "hard_codes": sorted({code for r in rows for code in r["hard_codes"]}),
        },
    }


def _monotonicity(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    checks: dict[str, Any] = {}
    for key, tolerance, label in (
        ("restructured_rate", _RESTRUCTURE_TOLERANCE, "restructured rate"),
        ("substitution_rate", _RESTRUCTURE_TOLERANCE, "lexical substitution"),
        ("burstiness_cv", 0.02, "burstiness CV"),
    ):
        points = [
            (int(block["level"]), float(block["measured"][key]))
            for block in blocks
            if block["measured"].get(key) is not None
        ]
        drops = [
            {
                "from": points[index][0],
                "to": points[index + 1][0],
                "delta": round(points[index + 1][1] - points[index][1], 4),
            }
            for index in range(len(points) - 1)
            if points[index + 1][1] < points[index][1] - tolerance
        ]
        checks[key] = {
            "label": label,
            "passed": not drops,
            "drops": drops,
            "values": [value for _level, value in points],
        }
    checks["passed"] = all(
        item["passed"] for key, item in checks.items() if key != "passed"
    )
    return checks


def _finalize_recommendations(blocks: list[dict[str, Any]], provider_mode: str) -> None:
    """Add distinctness and provider-coverage rules to the threshold decision."""
    previous: dict[str, Any] | None = None
    for block in blocks:
        reasons: list[str] = []
        measured = block["measured"]
        if block["recommended_shipped"] and previous is not None:
            restructure_gain = (
                float(measured.get("restructured_rate") or 0)
                - float(previous["measured"].get("restructured_rate") or 0)
            )
            substitution_gain = (
                float(measured.get("substitution_rate") or 0)
                - float(previous["measured"].get("substitution_rate") or 0)
            )
            if restructure_gain <= 0.01 and substitution_gain <= 0.01:
                reasons.append(
                    f"no measurable change over level {previous['level']}"
                )
        if block["recommended_shipped"] and int(block["level"]) >= 9 and provider_mode == "local":
            reasons.append(
                "local curve passes but the Groq path is unmeasured at this level"
            )
        if reasons:
            block["recommended_shipped"] = False
            block["recommendation"] = "; ".join(reasons)
        previous = block


def _write_report(path: Path, summary: dict[str, Any]) -> None:
    lines = [
        "# Edit levels: measured meaning-safety curve",
        "",
        f"Run at {summary['run_at']} with ``{summary['provider_mode']}`` provider",
        f"on {summary['rows']} dev rows.",
        "",
        "| Level | Restructured | Substitution | Burstiness CV | Fact recall | Meaning damage | Hard rate | Ship? |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for block in summary["levels"]:
        m = block["measured"]
        def fmt(value: Any, digits: int = 3) -> str:
            return "n/a" if value is None else f"{float(value):.{digits}f}"
        lines.append(
            f"| {block['level']} · {block['label']} | {fmt(m.get('restructured_rate'))} | "
            f"{fmt(m.get('substitution_rate'))} | {fmt(m.get('burstiness_cv'))} | "
            f"{fmt(m.get('fact_recall'))} | {fmt(m.get('meaning_damage'), 4)} | "
            f"{fmt(m.get('hard_rate'))} | "
            f"{'yes' if block['recommended_shipped'] else 'no'} ({block['recommendation']}) |"
        )
    lines.extend([
        "",
        "Monotonicity: " + ("pass" if summary["monotonicity"]["passed"] else "FAIL"),
        "",
    ])
    for key, check in summary["monotonicity"].items():
        if not isinstance(check, dict) or "passed" not in check:
            continue
        lines.append(f"- {check['label']}: " + ("pass" if check["passed"] else f"drops {check['drops']}"))
    lines.extend([
        "",
        "Meaning damage is ``1 - fact recall`` from the local fact ledger. It is a",
        "lower bound on semantic drift, not a full entailment check; embedding/NLI",
        "adapters remain disabled unless configured.",
        "",
        f"Recommended shipped levels: {summary['recommended_shipped']}.",
        f"Configured shipped levels: {summary['configured_shipped']}.",
    ])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure Phrasia's edit levels")
    parser.add_argument("--config", default="configs/baseline.yaml")
    parser.add_argument("--out", default="runs/levels")
    parser.add_argument("--limit", type=int, default=24)
    parser.add_argument("--levels", default="1,2,3,4,5,6,7,8,9,10")
    parser.add_argument("--split", default="dev")
    parser.add_argument("--ids", default="")
    args = parser.parse_args()

    config = load_config(args.config)
    config["run"]["split"] = args.split
    config["run"]["limit"] = args.limit
    config["run"]["allow_unshipped_level"] = True
    if args.ids:
        config["run"]["ids"] = [item.strip() for item in args.ids.split(",") if item.strip()]
    rows = select_rows(load_dataset(resolve_path(str(config["dataset"]))), config["run"])
    rows = rows[: args.limit] if args.limit else rows
    if not rows:
        raise SystemExit("No rows selected")

    numbers = [int(item) for item in args.levels.split(",") if item.strip()]
    specs = [level_table.get(number) for number in numbers]
    specs = [spec for spec in specs if spec is not None]
    unknown = [number for number in numbers if number not in level_table.all_levels()]
    if unknown:
        raise SystemExit(f"Unknown levels: {unknown}")

    out = resolve_path(args.out)
    if out.exists() and any(out.iterdir()):
        stamp = timestamp()
        out = out / stamp
    out.mkdir(parents=True, exist_ok=True)
    all_rows: list[dict[str, Any]] = []
    blocks: list[dict[str, Any]] = []
    for spec in specs:
        level_config = json.loads(json.dumps(config))
        level_config["run"]["level"] = spec.level
        level_config["run"]["split"] = args.split
        collected: list[dict[str, Any]] = []
        for index, row in enumerate(rows, start=1):
            result = provider.run_one(row, level_config)
            collected.append(_measure(row, result))
            all_rows.append({"level": spec.level, **collected[-1]})
            print(
                f"level {spec.level:>2} row {index}/{len(rows)} "
                f"{row['id']} {collected[-1]['latency_ms']:.0f} ms",
                flush=True,
            )
        blocks.append(_aggregate(collected, spec, config["metrics"]["bootstrap"]))

    _finalize_recommendations(blocks, str(config["provider"]["mode"]))

    summary = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "config": args.config,
        "provider_mode": config["provider"]["mode"],
        "split": args.split,
        "rows": len(rows),
        "row_ids": [str(row["id"]) for row in rows],
        "levels": blocks,
        "monotonicity": _monotonicity(blocks),
        "configured_shipped": [number for number, spec in level_table.all_levels().items() if spec.shipped],
        "recommended_shipped": [block["level"] for block in blocks if block["recommended_shipped"]],
    }
    (out / "rows.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in all_rows),
        encoding="utf-8",
    )
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _write_report(out / "report.md", summary)
    print("\n" + (out / "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
