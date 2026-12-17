"""Isotonic calibration and the metrics used to judge it.

Pure Python on purpose: the project has no heavy ML dependencies. Isotonic
regression is a pool-adjacent-violators fit of the observed label rate as a
monotone function of the raw score. It makes no distributional assumption and
cannot produce a probability outside ``0..1``.

The uncertainty band is a nonparametric bootstrap: resample the calibration
points, refit, and read the interval of the fitted values. That reflects the
small calibration set honestly instead of pretending the mapping is exact.

Probabilities are clamped to ``PROBABILITY_FLOOR .. 1 - PROBABILITY_FLOOR``.
Calibration cannot support certainty, and the product must never show an
absolute authorship claim. The clamp is part of the deployed function, so
the reported metrics are computed on the clamped values too.
"""
from __future__ import annotations

import math
import random
from bisect import bisect_right
from typing import Any, Iterable, Sequence

PROBABILITY_FLOOR = 0.01


def _grouped(points: Iterable[tuple[float, float]]) -> list[tuple[float, float, float]]:
    """Sort by x and merge ties: (x, sum of labels, weight)."""
    buckets: dict[float, list[float]] = {}
    for x, y in points:
        entry = buckets.setdefault(float(x), [0.0, 0.0])
        entry[0] += 1.0 if y else 0.0
        entry[1] += 1.0
    return [(x, value[0], value[1]) for x, value in sorted(buckets.items())]


def _pav(grouped: Sequence[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    """Pool adjacent violators. Returns (x_start, x_end, fitted_rate) blocks."""
    blocks: list[list[float]] = []
    for x, positives, weight in grouped:
        blocks.append([positives, weight, x, x])
        while len(blocks) > 1:
            left, right = blocks[-2], blocks[-1]
            if left[0] * right[1] <= right[0] * left[1]:
                break
            blocks[-2:] = [[
                left[0] + right[0],
                left[1] + right[1],
                left[2],
                right[3],
            ]]
    return [
        (block[2], block[3], block[0] / block[1] if block[1] else 0.0)
        for block in blocks
    ]


class IsotonicCalibrator:
    """Monotone map from a raw score to a probability."""

    def __init__(self, points: Sequence[tuple[float, float]]) -> None:
        if not points:
            raise ValueError("isotonic calibration needs at least one point")
        self._points = [(float(x), float(y)) for x, y in points]
        self._grouped = _grouped(self._points)
        self._blocks = _pav(self._grouped)
        self._starts = [block[0] for block in self._blocks]
        self._cache: dict[float, tuple[float, float]] = {}

    @property
    def knots(self) -> list[dict[str, float]]:
        return [
            {"x_start": start, "x_end": end, "y": round(value, 6)}
            for start, end, value in self._blocks
        ]

    @property
    def x_range(self) -> tuple[float, float]:
        return self._grouped[0][0], self._grouped[-1][0]

    def predict(self, x: float) -> float:
        value = float(x)
        index = bisect_right(self._starts, value) - 1
        if index < 0:
            index = 0
        raw = self._blocks[index][2]
        return min(1.0 - PROBABILITY_FLOOR, max(PROBABILITY_FLOOR, raw))

    def extrapolates(self, x: float) -> bool:
        low, high = self.x_range
        return not (low <= float(x) <= high)

    def bootstrap_aggregate(
        self,
        xs: Sequence[float],
        weights: Sequence[float] | None = None,
        *,
        iterations: int = 200,
        confidence: float = 0.90,
        seed: int = 12345,
    ) -> tuple[float | None, float | None]:
        """Bootstrap interval for the weighted mean of predict(x) over xs."""
        if not xs:
            return None, None
        weights = list(weights) if weights is not None else [1.0] * len(xs)
        total = sum(weights) or 1.0
        rng = random.Random(seed)
        estimates: list[float] = []
        n = len(self._points)
        for _ in range(max(50, iterations)):
            sample = [self._points[rng.randrange(n)] for _ in range(n)]
            fitted = IsotonicCalibrator(sample)
            value = sum(
                fitted.predict(x) * weight for x, weight in zip(xs, weights)
            ) / total
            estimates.append(value)
        if not estimates:
            return None, None
        alpha = (1.0 - confidence) / 2.0
        return (
            round(_percentile(estimates, alpha), 4),
            round(_percentile(estimates, 1.0 - alpha), 4),
        )


def _percentile(values: Sequence[float], fraction: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    low = int(math.floor(position))
    high = int(math.ceil(position))
    if low == high:
        return ordered[low]
    weight = position - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


# --- Metrics ---------------------------------------------------------------


def auroc(labels: Sequence[int], scores: Sequence[float]) -> float | None:
    """Area under the ROC curve via the Mann-Whitney statistic, ties averaged."""
    pairs = [(float(s), int(l)) for s, l in zip(scores, labels)]
    positives = sum(1 for _, label in pairs if label)
    negatives = len(pairs) - positives
    if not positives or not negatives:
        return None
    ordered = sorted(pairs, key=lambda item: item[0])
    ranks: dict[int, float] = {}
    index = 0
    while index < len(ordered):
        end = index
        while end + 1 < len(ordered) and ordered[end + 1][0] == ordered[index][0]:
            end += 1
        average = (index + end) / 2.0 + 1.0
        for position in range(index, end + 1):
            ranks[position] = average
        index = end + 1
    positive_rank_sum = sum(
        ranks[position]
        for position, (_, label) in enumerate(ordered)
        if label
    )
    return round(
        (positive_rank_sum - positives * (positives + 1) / 2.0)
        / (positives * negatives),
        4,
    )


def auprc(labels: Sequence[int], scores: Sequence[float]) -> float | None:
    """Average precision (step-wise), the chance-corrected-free PR summary."""
    pairs = sorted(zip(scores, labels), key=lambda item: item[0], reverse=True)
    positives = sum(1 for _, label in pairs if label)
    if not positives:
        return None
    hits = 0
    total = 0.0
    previous_recall = 0.0
    for index, (_, label) in enumerate(pairs, start=1):
        if not label:
            continue
        hits += 1
        recall = hits / positives
        total += (recall - previous_recall) * (hits / index)
        previous_recall = recall
    return round(total, 4)


def brier(labels: Sequence[int], probabilities: Sequence[float]) -> float | None:
    pairs = [(float(p), int(l)) for p, l in zip(probabilities, labels)]
    if not pairs:
        return None
    return round(sum((p - l) ** 2 for p, l in pairs) / len(pairs), 4)


def ece(
    labels: Sequence[int],
    probabilities: Sequence[float],
    *,
    bins: int = 10,
) -> float | None:
    """Expected calibration error with equal-frequency bins.

    Equal-frequency bins keep every bin populated on small samples; the bin
    count and the resulting granularity are stated wherever ECE is reported.
    """
    pairs = sorted(zip(probabilities, labels), key=lambda item: item[0])
    if not pairs:
        return None
    bin_size = max(1, math.ceil(len(pairs) / bins))
    total = 0.0
    for start in range(0, len(pairs), bin_size):
        chunk = pairs[start:start + bin_size]
        if not chunk:
            continue
        confidence = sum(float(p) for p, _ in chunk) / len(chunk)
        accuracy = sum(1 for _, label in chunk if label) / len(chunk)
        total += len(chunk) / len(pairs) * abs(confidence - accuracy)
    return round(total, 4)


def wilson_interval(successes: int, total: int, *, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a proportion."""
    if total <= 0:
        return 0.0, 1.0
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    margin = (
        z
        * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
        / denominator
    )
    return max(0.0, centre - margin), min(1.0, centre + margin)


def metric_block(
    labels: Sequence[int],
    probabilities: Sequence[float],
    *,
    bins: int = 10,
) -> dict[str, Any]:
    """All headline calibration metrics with the sample size attached."""
    pairs = [
        (int(label), float(probability))
        for label, probability in zip(labels, probabilities)
        if probability is not None
    ]
    if not pairs:
        return {
            "n": 0,
            "positives": 0,
            "auroc": None,
            "auprc": None,
            "brier": None,
            "ece": None,
            "ece_bins": bins,
        }
    labels_clean = [label for label, _ in pairs]
    probabilities_clean = [probability for _, probability in pairs]
    return {
        "n": len(pairs),
        "positives": sum(labels_clean),
        "auroc": auroc(labels_clean, probabilities_clean),
        "auprc": auprc(labels_clean, probabilities_clean),
        "brier": brier(labels_clean, probabilities_clean),
        "ece": ece(labels_clean, probabilities_clean, bins=bins),
        "ece_bins": bins,
    }
