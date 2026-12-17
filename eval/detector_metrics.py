"""Calibrated style-signal metrics for the evaluation harness.

The detector is evaluated on the *source* text of each row, because that is
what carries the human/AI label. The rewritten text's signal is recorded too,
but it has no ground-truth label and is only reported as a mean.

Every number here comes from the local detector. No external detector is
called. FPR is reported with Wilson intervals and the sample size attached,
because the informal/L2 groups are small.
"""

from __future__ import annotations

import random
from typing import Any, Callable, Sequence

from backend.detector.calibration import metric_block, wilson_interval

INFORMAL_DOMAINS = {"casual", "blog", "email", "non_native", "storytelling"}


def _percentile(values: Sequence[float], fraction: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    weight = position - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def _bootstrap(
    pairs: Sequence[tuple[int, float]],
    statistic: Callable[[Sequence[int], Sequence[float]], float | None],
    *,
    iterations: int,
    seed: int,
) -> tuple[float | None, float | None]:
    if len(pairs) < 3:
        return None, None
    rng = random.Random(seed)
    values: list[float] = []
    for _ in range(max(100, iterations)):
        sample = [pairs[rng.randrange(len(pairs))] for _ in range(len(pairs))]
        value = statistic(
            [label for label, _ in sample],
            [probability for _, probability in sample],
        )
        if value is not None:
            values.append(float(value))
    if not values:
        return None, None
    return round(_percentile(values, 0.025), 4), round(_percentile(values, 0.975), 4)


def _fpr(
    rows: Sequence[dict[str, Any]],
    *,
    threshold: float,
    domain_filter: Callable[[str], bool],
    provenance_filter: Callable[[str], bool] = lambda provenance: provenance != "authored_to_spec",
) -> dict[str, Any]:
    humans = [
        row
        for row in rows
        if row.get("source_type") == "human"
        and domain_filter(str(row.get("domain", "")))
        and provenance_filter(str(row.get("provenance") or "unknown"))
    ]
    flagged = [
        row
        for row in humans
        if (row.get("source_style_signal") or {}).get("p_ai") is not None
        and float(row["source_style_signal"]["p_ai"]) >= threshold
    ]
    total = len(humans)
    low, high = wilson_interval(len(flagged), total)
    return {
        "n": total,
        "false_positives": len(flagged),
        "fpr": round(len(flagged) / total, 4) if total else None,
        "ci95": [round(low, 4), round(high, 4)] if total else None,
        "threshold": threshold,
    }


def style_signal_metrics(
    rows: Sequence[dict[str, Any]],
    *,
    threshold: float = 0.5,
    iterations: int = 500,
    seed: int = 12345,
) -> dict[str, Any]:
    pairs: list[tuple[int, float]] = []
    for row in rows:
        signal = row.get("source_style_signal") or {}
        probability = signal.get("p_ai")
        if probability is None:
            continue
        pairs.append((1 if row.get("source_type") == "ai" else 0, float(probability)))

    overall = metric_block(
        [label for label, _ in pairs], [probability for _, probability in pairs]
    )
    auroc_low, auroc_high = _bootstrap(
        pairs,
        lambda labels, probs: _auroc(labels, probs),
        iterations=iterations,
        seed=seed,
    )
    ece_low, ece_high = _bootstrap(
        pairs,
        lambda labels, probs: _ece(labels, probs),
        iterations=iterations,
        seed=seed,
    )
    overall["auroc_ci95"] = [auroc_low, auroc_high]
    overall["ece_ci95"] = [ece_low, ece_high]

    by_split: dict[str, Any] = {}
    for split in ("dev", "heldout"):
        subset = [
            (1 if row.get("source_type") == "ai" else 0, float(row["source_style_signal"]["p_ai"]))
            for row in rows
            if row.get("split") == split
            and (row.get("source_style_signal") or {}).get("p_ai") is not None
        ]
        by_split[split] = metric_block(
            [label for label, _ in subset], [probability for _, probability in subset]
        )

    ai_rows = [row for row in rows if row.get("source_type") == "ai"]
    ai_flagged = [
        row
        for row in ai_rows
        if (row.get("source_style_signal") or {}).get("p_ai") is not None
        and float(row["source_style_signal"]["p_ai"]) >= threshold
    ]
    output_values = [
        float(row["output_style_signal"]["p_ai"])
        for row in rows
        if (row.get("output_style_signal") or {}).get("p_ai") is not None
    ]
    source_values = [probability for _, probability in pairs]

    return {
        "metrics": overall,
        "by_split": by_split,
        "fpr": {
            "casual": _fpr(rows, threshold=threshold, domain_filter=lambda d: d == "casual"),
            "non_native": _fpr(rows, threshold=threshold, domain_filter=lambda d: d == "non_native"),
            "informal": _fpr(rows, threshold=threshold, domain_filter=lambda d: d in INFORMAL_DOMAINS),
            "all_human": _fpr(rows, threshold=threshold, domain_filter=lambda d: True),
            "authored_to_spec": _fpr(
                rows,
                threshold=threshold,
                domain_filter=lambda d: True,
                provenance_filter=lambda provenance: provenance == "authored_to_spec",
            ),
        },
        "tpr_at_threshold": {
            "n": len(ai_rows),
            "detected": len(ai_flagged),
            "tpr": round(len(ai_flagged) / len(ai_rows), 4) if ai_rows else None,
            "threshold": threshold,
        },
        "mean_p_ai_source": round(sum(source_values) / len(source_values), 4) if source_values else None,
        "mean_p_ai_output": round(sum(output_values) / len(output_values), 4) if output_values else None,
        "threshold": threshold,
        "model_version": _model_version(rows),
        "caveats": [
            "This is a style signal, not an authorship verdict.",
            "FPR groups other than all_human are small; the Wilson interval "
            "shows how little they pin down.",
            "The authored_to_spec group is not natural human text: it was "
            "written for the eval spec and is reported separately.",
            "The AI label comes from the repository fixtures, all short and "
            "from unrecorded source models.",
            "Held-out metrics are reported once; the calibration was fit on "
            "dev only.",
        ],
    }


def _model_version(rows: Sequence[dict[str, Any]]) -> str:
    for row in rows:
        signal = row.get("source_style_signal") or {}
        if signal.get("model_version"):
            return str(signal["model_version"])
    return "unknown"


def _auroc(labels: Sequence[int], probabilities: Sequence[float]) -> float | None:
    from backend.detector.calibration import auroc

    return auroc(labels, probabilities)


def _ece(labels: Sequence[int], probabilities: Sequence[float]) -> float | None:
    from backend.detector.calibration import ece

    return ece(labels, probabilities)
