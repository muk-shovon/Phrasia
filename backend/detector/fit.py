"""Fit the isotonic calibration for the style signal.

    python -m backend.detector.fit

Uses only the dev split of the versioned dataset. The held-out split is never
read here: fitting is tuning, and held-out rows are for evaluation only. The
eval harness reports held-out metrics after this artifact exists.

Writes ``backend/detector/data/calibration.v1.json`` and the reliability plot
``docs/assets/style-signal-calibration-v1.svg``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.detector.calibration import IsotonicCalibrator, metric_block
from backend.detector.model import (
    BOOTSTRAP_ITERATIONS,
    BAND_CONFIDENCE,
    DATA,
    WINDOW_STRIDE,
    WINDOW_WORDS,
    HeuristicBackbone,
    _window_spans,
)
from eval.config import ROOT
from eval.dataset import load_dataset

DATASET = ROOT / "eval" / "data" / "prompts.v1.jsonl"
OUT = DATA / "calibration.v1.json"
PLOT = ROOT / "docs" / "assets" / "style-signal-calibration-v1.svg"
FOLDS = 5


def _points(rows: list[dict[str, Any]], backbone: HeuristicBackbone) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for row in rows:
        label = 1.0 if row["source_type"] == "ai" else 0.0
        for start, end in _window_spans(str(row["text"])):
            raw = backbone.score(str(row["text"])[start:end])
            points.append((raw, label))
    return points


def _cross_validated(
    points: list[tuple[float, float]],
) -> tuple[list[tuple[float, float]], int]:
    """Stratified k-fold predictions, deterministic (no random seed needed)."""
    positives = [point for point in points if point[1] >= 0.5]
    negatives = [point for point in points if point[1] < 0.5]
    folds: list[list[tuple[float, float]]] = [[] for _ in range(FOLDS)]
    for group in (positives, negatives):
        for index, point in enumerate(group):
            folds[index % FOLDS].append(point)
    predictions: list[tuple[float, float]] = []
    for number in range(FOLDS):
        train = [point for i, fold in enumerate(folds) if i != number for point in fold]
        test = folds[number]
        if not train or not test:
            continue
        calibrator = IsotonicCalibrator(train)
        predictions.extend((calibrator.predict(x), label) for x, label in test)
    return predictions, FOLDS


def _metrics(pairs: list[tuple[float, float]]) -> dict[str, Any]:
    return metric_block([int(label) for _, label in pairs], [p for p, _ in pairs])


def _svg(metrics: dict[str, Any], pairs: list[tuple[float, float]]) -> str:
    width, height = 660, 440
    left, right, top, bottom = 70, 620, 60, 330
    plot_w, plot_h = right - left, bottom - top
    bins = 10
    ordered = sorted(pairs)
    size = max(1, len(ordered) // bins + (1 if len(ordered) % bins else 0))
    groups = [ordered[i:i + size] for i in range(0, len(ordered), size)]
    points = []
    for group in groups:
        if not group:
            continue
        predicted = sum(p for p, _ in group) / len(group)
        observed = sum(label for _, label in group) / len(group)
        points.append((predicted, observed, len(group)))

    def sx(value: float) -> float:
        return left + value * plot_w

    def sy(value: float) -> float:
        return bottom - value * plot_h

    elements = [
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{left}" y="28" font-family="Segoe UI, Arial" font-size="16" '
        f'font-weight="600" fill="#1f2933">Style-signal calibration (5-fold cross-validated, dev split)</text>',
        f'<text x="{left}" y="46" font-family="Segoe UI, Arial" font-size="12" '
        f'fill="#52606d">n={metrics["n"]} windows, {metrics["positives"]} AI windows, '
        f'ECE={metrics["ece"]}, Brier={metrics["brier"]}, AUROC={metrics["auroc"]}</text>',
    ]
    for step in range(11):
        value = step / 10
        elements.append(
            f'<line x1="{sx(value):.1f}" y1="{top}" x2="{sx(value):.1f}" y2="{bottom}" '
            f'stroke="#e4e7eb" stroke-width="1"/>'
        )
        elements.append(
            f'<line x1="{left}" y1="{sy(value):.1f}" x2="{right}" y2="{sy(value):.1f}" '
            f'stroke="#e4e7eb" stroke-width="1"/>'
        )
        elements.append(
            f'<text x="{sx(value):.1f}" y="{bottom + 18}" text-anchor="middle" '
            f'font-family="Segoe UI, Arial" font-size="10" fill="#52606d">{value:.1f}</text>'
        )
        elements.append(
            f'<text x="{left - 10}" y="{sy(value) + 3:.1f}" text-anchor="end" '
            f'font-family="Segoe UI, Arial" font-size="10" fill="#52606d">{value:.1f}</text>'
        )
    elements.append(
        f'<line x1="{left}" y1="{bottom}" x2="{right}" y2="{top}" stroke="#9aa5b1" '
        f'stroke-width="1.5" stroke-dasharray="6 4"/>'
    )
    curve = " ".join(f"{sx(p):.1f},{sy(o):.1f}" for p, o, _ in points)
    elements.append(
        f'<polyline points="{curve}" fill="none" stroke="#2f6f5e" stroke-width="2"/>'
    )
    for predicted, observed, count in points:
        elements.append(
            f'<circle cx="{sx(predicted):.1f}" cy="{sy(observed):.1f}" r="{3 + count ** 0.5:.1f}" '
            f'fill="#2f6f5e" fill-opacity="0.75"/>'
        )
    elements.append(
        f'<text x="{(left + right) / 2}" y="{bottom + 40}" text-anchor="middle" '
        f'font-family="Segoe UI, Arial" font-size="12" fill="#1f2933">Predicted probability</text>'
    )
    elements.append(
        f'<text x="18" y="{(top + bottom) / 2}" text-anchor="middle" '
        f'transform="rotate(-90 18 {(top + bottom) / 2})" '
        f'font-family="Segoe UI, Arial" font-size="12" fill="#1f2933">Observed AI share</text>'
    )
    elements.append(
        f'<text x="{left}" y="{height - 18}" font-family="Segoe UI, Arial" font-size="10" '
        f'fill="#52606d">Marker size grows with the number of windows in the bin. '
        f'Dashed line = perfect calibration. This is a style signal, not an authorship verdict.</text>'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">\n  '
        + "\n  ".join(elements)
        + "\n</svg>\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fit the style-signal calibration.")
    parser.add_argument("--dataset", default=str(DATASET))
    args = parser.parse_args(argv)

    rows = load_dataset(args.dataset)
    dev = [row for row in rows if row["split"] == "dev"]
    if not dev:
        raise SystemExit("no dev rows in the dataset")

    backbone = HeuristicBackbone()
    points = _points(dev, backbone)
    positives = sum(1 for _, label in points if label)
    if positives < 5:
        raise SystemExit(f"only {positives} AI windows; refusing to fit a calibration")
    calibrator = IsotonicCalibrator(points)

    in_sample = _metrics(
        [(calibrator.predict(x), label) for x, label in points]
    )
    cv_pairs, folds = _cross_validated(points)
    cross_validated = _metrics(cv_pairs)

    dataset_hash = hashlib.sha256(Path(args.dataset).read_bytes()).hexdigest()
    artifact = {
        "version": "1.0.0",
        "backbone": backbone.name,
        "backbone_version": backbone.version,
        "fitted_at": datetime.now(timezone.utc).isoformat(),
        "command": "python -m backend.detector.fit",
        "dataset": str(Path(args.dataset)),
        "dataset_sha256": dataset_hash,
        "split": "dev",
        "window_words": WINDOW_WORDS,
        "window_stride": WINDOW_STRIDE,
        "band_confidence": BAND_CONFIDENCE,
        "band_iterations": BOOTSTRAP_ITERATIONS,
        "isotonic_points": [[round(x, 6), int(y)] for x, y in points],
        "isotonic_knots": calibrator.knots,
        "metrics": {
            "in_sample": in_sample,
            "cross_validated": {**cross_validated, "folds": folds},
        },
        "caveats": [
            "Calibration points are windows, so long documents contribute "
            "more points than short ones.",
            "AI windows come only from the repository's 20 short AI fixtures; "
            "the high-score region is sparsely supported.",
            "Cross-validated metrics are the honest estimates; in-sample "
            "metrics are optimistic by construction.",
            "The backbone is a heuristic pattern signal, not a transformer.",
        ],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    PLOT.parent.mkdir(parents=True, exist_ok=True)
    PLOT.write_text(_svg(cross_validated, cv_pairs), encoding="utf-8")

    print(json.dumps({
        "points": len(points),
        "positives": positives,
        "in_sample": in_sample,
        "cross_validated": cross_validated,
        "wrote": [str(OUT), str(PLOT)],
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
