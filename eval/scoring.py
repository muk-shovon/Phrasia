"""Metric extraction, bootstrap confidence intervals and reports."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path
from statistics import mean
from typing import Any, Callable, Iterable, Sequence

from eval.dataset import counts as dataset_counts
from eval.detector_metrics import style_signal_metrics
from eval.detectors import load_detectors
from eval.change import change_metrics
from eval.fluency import fluency_metrics
from eval.meaning import meaning_metrics

BINARY = {
    "proxy_pass": "proxy_pass_rate",
    "hard_violation": "hard_violation_rate",
    "soft_violation": "soft_violation_rate",
    "unchanged": "unchanged_rate",
    "fallback": "fallback_rate",
    "repair": "repair_rate",
    "coverage_pass": "changed_coverage_rate",
    "error": "error_rate",
}

CONTINUOUS = {
    "fact_recall": "fact_recall",
    "fact_precision": "fact_precision",
    "changed_share": "changed_share",
    "sentence_changed_rate": "sentence_changed_rate",
    "grammar_error_delta": "grammar_error_delta",
    "readability_delta": "readability_delta",
    "perplexity_delta": "perplexity_delta",
    "lexical_similarity": "lexical_similarity",
    "embedding_similarity": "embedding_similarity",
    "nli_entailment": "nli_entailment",
}


def _number(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def percentile(values: Sequence[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    position = (len(ordered) - 1) * fraction
    low = int(math.floor(position))
    high = int(math.ceil(position))
    if low == high:
        return round(ordered[low], 3)
    weight = position - low
    return round(ordered[low] * (1 - weight) + ordered[high] * weight, 3)


def bootstrap_ci(
    values: Iterable[float],
    *,
    iterations: int = 1000,
    confidence: float = 0.95,
    seed: int = 12345,
    statistic: Callable[[Sequence[float]], float] = mean,
) -> tuple[float | None, float | None, float | None]:
    """Percentile bootstrap for a mean (or another statistic)."""
    data = [value for value in values if value is not None]
    if not data:
        return None, None, None
    point = round(float(statistic(data)), 3)
    if len(data) == 1:
        return point, point, point
    rng = random.Random(seed)
    samples: list[float] = []
    for _ in range(max(100, int(iterations))):
        resample = [data[rng.randrange(len(data))] for _ in range(len(data))]
        samples.append(float(statistic(resample)))
    alpha = (1.0 - confidence) / 2.0
    return point, percentile(samples, alpha), percentile(samples, 1.0 - alpha)


def _style_signal(text: str) -> dict[str, Any] | None:
    """Compact calibrated signal for one text (no per-sentence payload)."""
    from backend.detector import get_detector

    result = get_detector().predict(text)
    band = result.get("uncertainty_band") or {}
    return {
        "p_ai": result.get("p_ai"),
        "p_human": result.get("p_human"),
        "band_low": band.get("low"),
        "band_high": band.get("high"),
        "band_level": band.get("level"),
        "calibrated": bool(result.get("calibrated")),
        "model_version": str(result.get("model_version") or "unknown"),
    }


def row_metrics(
    row: dict[str, Any],
    run: dict[str, Any],
    config: dict[str, Any],
) -> dict[str, Any]:
    result = run["result"]
    rewritten = str(result.get("text", ""))
    meta = result.get("meta", {})
    usage = run.get("usage", {})
    stats = run.get("ai_stats", {})
    requested_mode = str(run.get("provider", {}).get("requested_mode", ""))
    actual_mode = str(meta.get("ai_mode", "rule"))
    provider_attempted = bool(stats.get("attempted")) or actual_mode == "groq"

    detectors = load_detectors(config.get("metrics", {}))
    detector_results = {detector.name: detector.detect(rewritten) for detector in detectors}
    proxy = detector_results.get("internal_proxy", {})
    meaning = meaning_metrics(
        str(row["text"]), rewritten, config.get("metrics", {}).get("semantic", {})
    )
    fluency = fluency_metrics(str(row["text"]), rewritten)
    change = change_metrics(str(row["text"]), rewritten)
    style_config = config.get("metrics", {}).get("style_signal") or {}
    style_enabled = bool(style_config.get("enabled", True))
    source_style = _style_signal(str(row["text"])) if style_enabled else None
    output_style = _style_signal(rewritten) if style_enabled else None

    prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
    completion_tokens = int(usage.get("completion_tokens", 0) or 0)
    total_tokens = int(usage.get("total_tokens", 0) or 0)
    pricing = config.get("pricing", {})
    input_price = float(pricing.get("input_usd_per_million", 0.0))
    output_price = float(pricing.get("output_usd_per_million", 0.0))
    pricing_set = input_price > 0.0 or output_price > 0.0
    cost = (
        prompt_tokens / 1_000_000.0 * input_price
        + completion_tokens / 1_000_000.0 * output_price
        if pricing_set
        else None
    )
    # Local runs (including the in-process ML engine) make no provider calls,
    # so zero tokens would look like a measurement. Mark them untracked instead.
    tokens_tracked = bool(actual_mode == "groq" or total_tokens or usage.get("calls"))

    changed = meta.get("changed_coverage") if isinstance(meta.get("changed_coverage"), dict) else {}
    eligible = int(changed.get("eligible", 0) or 0)
    changed_count = int(changed.get("changed", 0) or 0)
    coverage_rate = (changed_count / eligible) if eligible else None
    coverage_pass = bool(changed.get("passed")) if changed else None

    fallback_paragraphs = int(stats.get("fallback_paragraphs", 0) or 0)
    paragraphs = int(stats.get("paragraphs", 0) or 0)
    # The in-process ML engine and the deterministic rule engine are primary
    # local paths, not fallbacks. A provider-backed result (Groq or ML) is a
    # fallback only when paragraphs fell back; a rule result is a fallback only
    # when a provider was attempted and failed.
    fallback = bool(
        (actual_mode in {"groq", "ml"} and fallback_paragraphs > 0)
        or (actual_mode == "rule" and provider_attempted)
    )
    repair = bool(int(stats.get("repair_rounds", 0) or 0) > 0)

    return {
        "id": row["id"],
        "source_type": row["source_type"],
        "domain": row["domain"],
        "length_bucket": row["length_bucket"],
        "split": row.get("split", "dev"),
        "word_count": int(row.get("word_count") or len(str(row["text"]).split())),
        "provenance": str(row.get("provenance") or "unknown"),
        "status": "ok",
        "latency_ms": round(float(run.get("latency_ms", 0.0)), 2),
        "provider": {
            "requested_mode": requested_mode,
            "actual_mode": actual_mode,
            "models": list(run.get("provider", {}).get("models") or []),
            "attempted": provider_attempted,
        },
        "tokens": {
            "prompt": prompt_tokens,
            "completion": completion_tokens,
            "total": total_tokens,
            "tracked": tokens_tracked,
            "estimated": bool(total_tokens and not usage.get("calls")),
        },
        "pricing_configured": pricing_set,
        "cost_usd": round(cost, 6) if cost is not None else None,
        "detectors": detector_results,
        "source_style_signal": source_style,
        "output_style_signal": output_style,
        "meaning": meaning,
        "fluency": fluency,
        "change": change,
        "changed_coverage": {
            "eligible": eligible,
            "changed": changed_count,
            "rate": coverage_rate,
            "passed": coverage_pass,
        },
        "fallback": fallback,
        "fallback_paragraphs": fallback_paragraphs,
        "paragraphs": paragraphs,
        "repair": repair,
        "repair_rounds": int(stats.get("repair_rounds", 0) or 0),
        "retries": int(stats.get("retries", 0) or 0),
        "output_word_count": len(rewritten.split()),
        "text": rewritten,
    }


def error_row(row: dict[str, Any], error: str, latency_ms: float) -> dict[str, Any]:
    return {
        "id": row["id"],
        "source_type": row["source_type"],
        "domain": row["domain"],
        "length_bucket": row["length_bucket"],
        "split": row.get("split", "dev"),
        "word_count": int(row.get("word_count") or len(str(row["text"]).split())),
        "provenance": str(row.get("provenance") or "unknown"),
        "status": "error",
        "error": error,
        "latency_ms": round(latency_ms, 2),
        "provider": {"requested_mode": "", "actual_mode": "", "models": [], "attempted": True},
        "tokens": {"prompt": 0, "completion": 0, "total": 0, "tracked": False, "estimated": False},
        "pricing_configured": False,
        "cost_usd": None,
        "detectors": {},
        "source_style_signal": None,
        "output_style_signal": None,
        "meaning": {},
        "fluency": {},
        "change": {"identical": None, "changed_share": None, "sentence_changed_rate": None},
        "changed_coverage": {"eligible": 0, "changed": 0, "rate": None, "passed": False},
        "fallback": False,
        "fallback_paragraphs": 0,
        "paragraphs": 0,
        "repair": False,
        "repair_rounds": 0,
        "retries": 0,
        "output_word_count": 0,
        "text": "",
    }


def _flat_metrics(row: dict[str, Any]) -> dict[str, Any]:
    """Flatten a result row into the values the aggregate consumes."""
    detector_values = row.get("detectors", {})
    proxy = detector_values.get("internal_proxy", {}) if isinstance(detector_values, dict) else {}
    meaning = row.get("meaning", {}) if isinstance(row.get("meaning"), dict) else {}
    fluency = row.get("fluency", {}) if isinstance(row.get("fluency"), dict) else {}
    coverage = row.get("changed_coverage", {}) if isinstance(row.get("changed_coverage"), dict) else {}
    change = row.get("change", {}) if isinstance(row.get("change"), dict) else {}
    tokens = row.get("tokens", {}) if isinstance(row.get("tokens"), dict) else {}
    hard = meaning.get("hard")
    soft = meaning.get("soft")
    changed_rate = _number(coverage.get("rate"))
    tracked_tokens = tokens.get("total") if tokens.get("tracked") else None
    return {
        "proxy_pass": bool(proxy.get("passed")) if proxy else None,
        "proxy_score": _number(proxy.get("score")),
        "hard_violation": bool((hard or 0) > 0) if hard is not None else None,
        "hard_count": _number(hard),
        "soft_violation": bool((soft or 0) > 0) if soft is not None else None,
        "soft_count": _number(soft),
        "fact_recall": _number(meaning.get("fact_recall")),
        "fact_precision": _number(meaning.get("fact_precision")),
        "lexical_similarity": _number(meaning.get("lexical_similarity")),
        "embedding_similarity": _number(meaning.get("embedding_similarity")),
        "nli_entailment": _number(meaning.get("nli_entailment")),
        "unchanged": change.get("identical") if isinstance(change.get("identical"), bool) else None,
        "changed_share": _number(change.get("changed_share")),
        "sentence_changed_rate": _number(change.get("sentence_changed_rate")),
        "grammar_error_delta": _number(fluency.get("grammar_error_delta")),
        "readability_delta": _number(fluency.get("readability_delta")),
        "perplexity_delta": _number(fluency.get("perplexity_delta")),
        "fallback": bool(row.get("fallback")),
        "repair": bool(row.get("repair")),
        "coverage_pass": bool(coverage.get("passed")) if coverage.get("passed") is not None else None,
        "coverage_rate": changed_rate,
        "error": row.get("status") == "error",
        "style_p_ai": _number(
            (row.get("source_style_signal") or {}).get("p_ai")
            if isinstance(row.get("source_style_signal"), dict)
            else None
        ),
        "latency_ms": _number(row.get("latency_ms")),
        "tokens": _number(tracked_tokens),
        "cost_usd": _number(row.get("cost_usd")),
        "words": _number(row.get("word_count")),
    }


def _values(flat: list[dict[str, Any]], key: str) -> list[float]:
    values: list[float] = []
    for item in flat:
        value = item.get(key)
        if value is None:
            continue
        values.append(float(value))
    return values


def _binary_rate(values: Sequence[float]) -> float | None:
    return round(sum(1 for value in values if value) / len(values), 4) if values else None


def _metric_block(
    flat: list[dict[str, Any]],
    key: str,
    *,
    binary: bool,
    bootstrap: dict[str, Any],
    seed: int,
) -> dict[str, Any]:
    values = _values(flat, key)
    if binary:
        if not values:
            return {"value": None, "ci_low": None, "ci_high": None, "n": 0}
        point, low, high = bootstrap_ci(
            [1.0 if value else 0.0 for value in values],
            iterations=int(bootstrap.get("iterations", 1000)),
            confidence=float(bootstrap.get("confidence", 0.95)),
            seed=seed,
        )
        return {
            "value": _binary_rate(values),
            "mean": point,
            "ci_low": low,
            "ci_high": high,
            "n": len(values),
        }
    point, low, high = bootstrap_ci(
        values,
        iterations=int(bootstrap.get("iterations", 1000)),
        confidence=float(bootstrap.get("confidence", 0.95)),
        seed=seed,
    )
    return {"value": point, "ci_low": low, "ci_high": high, "n": len(values)}


def _group_metrics(
    rows: list[dict[str, Any]],
    key: str,
    *,
    bootstrap: dict[str, Any],
    seed: int,
) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(str(row.get(key) or "none"), []).append(_flat_metrics(row))
    out: dict[str, Any] = {}
    for name, flat in sorted(groups.items()):
        latency = _values(flat, "latency_ms")
        out[name] = {
            "n": len(flat),
            "hard_violation_rate": _metric_block(
                flat, "hard_violation", binary=True, bootstrap=bootstrap, seed=seed
            )["value"],
            "fact_recall": _metric_block(
                flat, "fact_recall", binary=False, bootstrap=bootstrap, seed=seed
            )["value"],
            "proxy_pass_rate": _metric_block(
                flat, "proxy_pass", binary=True, bootstrap=bootstrap, seed=seed
            )["value"],
            "fallback_rate": _metric_block(
                flat, "fallback", binary=True, bootstrap=bootstrap, seed=seed
            )["value"],
            "error_rate": _metric_block(
                flat, "error", binary=True, bootstrap=bootstrap, seed=seed
            )["value"],
            "grammar_error_delta": _metric_block(
                flat, "grammar_error_delta", binary=False, bootstrap=bootstrap, seed=seed
            )["value"],
            "latency_ms_p50": percentile(latency, 0.5),
            "latency_ms_p95": percentile(latency, 0.95),
        }
    return out


def aggregate(
    rows: list[dict[str, Any]],
    config: dict[str, Any],
    *,
    meta: dict[str, Any],
) -> dict[str, Any]:
    bootstrap = config.get("metrics", {}).get("bootstrap", {})
    seed = int(config.get("run", {}).get("seed", 12345))
    style_config = config.get("metrics", {}).get("style_signal") or {}
    style_enabled = bool(style_config.get("enabled", True))
    flat = [_flat_metrics(row) for row in rows]
    metrics: dict[str, Any] = {}
    for key, name in BINARY.items():
        metrics[name] = _metric_block(
            flat, key, binary=True, bootstrap=bootstrap, seed=seed
        )
    for key, name in CONTINUOUS.items():
        metrics[name] = _metric_block(
            flat, key, binary=False, bootstrap=bootstrap, seed=seed
        )

    latency = _values(flat, "latency_ms")
    token_values = _values(flat, "tokens")
    cost_values = _values(flat, "cost_usd")
    words = sum(_values(flat, "words"))
    metrics["latency_ms_p50"] = {
        "value": percentile(latency, 0.5),
        "n": len(latency),
    }
    metrics["latency_ms_p95"] = {
        "value": percentile(latency, 0.95),
        "n": len(latency),
    }
    metrics["tokens_per_1k_words"] = {
        "value": (
            round(sum(token_values) / (words / 1000.0), 3)
            if token_values and words
            else None
        ),
        "n": len(token_values),
    }
    metrics["cost_usd_per_1k_words"] = {
        "value": (
            round(sum(cost_values) / (words / 1000.0), 6)
            if cost_values and words
            else None
        ),
        "n": len(cost_values),
    }
    metrics["cost_usd_total"] = {
        "value": round(sum(cost_values), 6) if cost_values else None,
        "n": len(cost_values),
    }

    # Per-detector rates (the internal proxy is already above).
    detector_names = sorted({
        name
        for row in rows
        for name in (row.get("detectors") or {})
        if name != "internal_proxy"
    })
    for name in detector_names:
        values = [
            1.0 if (row.get("detectors", {}).get(name, {}) or {}).get("passed") else 0.0
            for row in rows
            if isinstance(row.get("detectors", {}).get(name), dict)
            and (row["detectors"][name] or {}).get("available", True)
        ]
        point, low, high = bootstrap_ci(
            values,
            iterations=int(bootstrap.get("iterations", 1000)),
            confidence=float(bootstrap.get("confidence", 0.95)),
            seed=seed,
        )
        metrics[f"external_detector_{name}_pass_rate"] = {
            "value": _binary_rate(values),
            "ci_low": low,
            "ci_high": high,
            "n": len(values),
        }

    hard_codes: dict[str, int] = {}
    soft_codes: dict[str, int] = {}
    for row in rows:
        meaning = row.get("meaning", {}) if isinstance(row.get("meaning"), dict) else {}
        for code in meaning.get("hard_codes") or []:
            hard_codes[str(code)] = hard_codes.get(str(code), 0) + 1
        for code in meaning.get("soft_codes") or []:
            soft_codes[str(code)] = soft_codes.get(str(code), 0) + 1

    summary = {
        "meta": meta,
        "counts": dataset_counts(rows),
        "status": {
            "ok": sum(1 for row in rows if row.get("status") == "ok"),
            "error": sum(1 for row in rows if row.get("status") == "error"),
        },
        "metrics": metrics,
        "hard_codes": dict(sorted(hard_codes.items(), key=lambda item: (-item[1], item[0]))),
        "soft_codes": dict(sorted(soft_codes.items(), key=lambda item: (-item[1], item[0]))),
        "by_source_type": _group_metrics(
            rows, "source_type", bootstrap=bootstrap, seed=seed
        ),
        "by_domain": _group_metrics(rows, "domain", bootstrap=bootstrap, seed=seed),
        "by_length_bucket": _group_metrics(
            rows, "length_bucket", bootstrap=bootstrap, seed=seed
        ),
        "by_split": _group_metrics(rows, "split", bootstrap=bootstrap, seed=seed),
        "style_signal": (
            style_signal_metrics(
                rows,
                threshold=float(style_config.get("threshold", 0.5)),
                iterations=int(style_config.get("bootstrap_iterations", 500)),
                seed=seed,
            )
            if style_enabled and any(row.get("source_style_signal") for row in rows)
            else None
        ),
        "safety": {
            "hard_violation_rate": metrics["hard_violation_rate"]["value"],
            "fact_recall": metrics["fact_recall"]["value"],
            "error_rate": metrics["error_rate"]["value"],
        },
        "caveats": [
            "The internal proxy is a local heuristic pattern signal, not a "
            "commercial detector score and not an authorship verdict.",
            "Embedding similarity and NLI entailment are optional adapters; "
            "they are reported as null when disabled.",
            "Held-out rows are frozen and must not be used for tuning.",
            "A local-provider run measures the deterministic engine, not the "
            "Groq creative path.",
            "Token and cost metrics are null unless the provider actually "
            "reported usage and pricing is configured.",
        ],
    }
    return summary


def _fmt(value: object, digits: int = 3) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _ci(block: dict[str, Any]) -> str:
    low = block.get("ci_low")
    high = block.get("ci_high")
    if low is None or high is None:
        return "—"
    return f"[{low:.3f}, {high:.3f}]"


def _pairs(values: dict[str, Any] | None) -> str:
    if not values:
        return "none"
    return ", ".join(f"{name} {count}" for name, count in values.items())


def report_markdown(summary: dict[str, Any]) -> str:
    meta = summary["meta"]
    metrics = summary["metrics"]
    lines = [
        "# Phrasia evaluation report",
        "",
        "## Run",
        "",
        f"- Run at: `{meta.get('run_at')}`",
        f"- Git SHA: `{meta.get('git_sha')}`",
        f"- Config SHA-256: `{meta.get('config_sha256')}`",
        f"- Dataset SHA-256: `{meta.get('dataset_sha256')}`",
        f"- Dataset: `{meta.get('dataset')}`",
        f"- Provider mode: `{meta.get('provider_mode')}`",
        f"- Provider availability: `{json.dumps(meta.get('provider_available', {}), sort_keys=True)}`",
        f"- Seed: `{meta.get('seed')}`",
        f"- Rows: {summary['counts']['total']} "
        f"(sources: {_pairs(summary['counts']['by_source_type'])}; "
        f"splits: {_pairs(summary['counts']['by_split'])})",
        f"- Words: {summary['counts']['words']}",
        "",
        "## Headline metrics",
        "",
        "| Metric | Value | 95% CI | n |",
        "| --- | ---: | ---: | ---: |",
    ]
    order = [
        "hard_violation_rate",
        "soft_violation_rate",
        "fact_recall",
        "fact_precision",
        "proxy_pass_rate",
        "unchanged_rate",
        "changed_share",
        "sentence_changed_rate",
        "changed_coverage_rate",
        "fallback_rate",
        "repair_rate",
        "error_rate",
        "grammar_error_delta",
        "readability_delta",
        "perplexity_delta",
        "latency_ms_p50",
        "latency_ms_p95",
        "tokens_per_1k_words",
        "cost_usd_per_1k_words",
    ]
    for name in order:
        block = metrics.get(name, {})
        lines.append(
            f"| `{name}` | {_fmt(block.get('value'))} | {_ci(block)} | "
            f"{block.get('n', 0)} |"
        )
    for name, block in sorted(metrics.items()):
        if name.startswith("external_detector_"):
            lines.append(
                f"| `{name}` | {_fmt(block.get('value'))} | {_ci(block)} | "
                f"{block.get('n', 0)} |"
            )

    lines.extend([
        "",
        "## Violation codes",
        "",
        "| Severity | Code | Rows |",
        "| --- | --- | ---: |",
    ])
    for code, count in (summary.get("hard_codes") or {}).items():
        lines.append(f"| hard | `{code}` | {count} |")
    for code, count in (summary.get("soft_codes") or {}).items():
        lines.append(f"| soft | `{code}` | {count} |")
    if not summary.get("hard_codes") and not summary.get("soft_codes"):
        lines.append("| — | none | 0 |")

    lines.extend([
        "",
        "## Style signal (calibrated)",
        "",
    ])
    style = summary.get("style_signal")
    if not style:
        lines.append("No style-signal metrics in this run.")
    else:
        block = style["metrics"]
        lines.extend([
            f"- Model: `{style.get('model_version')}`",
            f"- Decision threshold for FPR/TPR: {style.get('threshold')}",
            f"- Mean p(AI): source {_fmt(style.get('mean_p_ai_source'))}, "
            f"output {_fmt(style.get('mean_p_ai_output'))}",
            "",
            "| Metric | Value | 95% CI | n | positives |",
            "| --- | ---: | ---: | ---: | ---: |",
        ])
        for name, key in (
            ("AUROC", "auroc"),
            ("AUPRC", "auprc"),
            ("ECE (10 equal-frequency bins)", "ece"),
            ("Brier", "brier"),
        ):
            value = block.get(key)
            ci = (
                f"[{block['auroc_ci95'][0]}, {block['auroc_ci95'][1]}]"
                if key == "auroc" and block.get("auroc_ci95")
                else f"[{block['ece_ci95'][0]}, {block['ece_ci95'][1]}]"
                if key == "ece" and block.get("ece_ci95")
                else "—"
            )
            lines.append(
                f"| {name} | {_fmt(value)} | {ci} | {block.get('n', 0)} | "
                f"{block.get('positives', 0)} |"
            )
        lines.extend([
            "",
            "False-positive rate on human text:",
            "",
            "| Group | n | Flagged | FPR | 95% CI |",
            "| --- | ---: | ---: | ---: | ---: |",
        ])
        for group, values in style.get("fpr", {}).items():
            ci = values.get("ci95")
            lines.append(
                f"| {group} | {values.get('n', 0)} | {values.get('false_positives', 0)} | "
                f"{_fmt(values.get('fpr'))} | "
                f"{f'[{ci[0]}, {ci[1]}]' if ci else '—'} |"
            )
        tpr = style.get("tpr_at_threshold", {})
        lines.extend([
            "",
            f"AI recall at threshold: {tpr.get('detected', 0)}/{tpr.get('n', 0)} "
            f"= {_fmt(tpr.get('tpr'))}",
            "",
            "This is a style signal, not an authorship verdict. FPR groups are "
            "small; read the intervals, not just the point estimates.",
        ])

    for group_key, title in (
        ("by_source_type", "By source type"),
        ("by_length_bucket", "By length bucket"),
        ("by_split", "By split"),
        ("by_domain", "By domain"),
    ):
        lines.extend([
            "",
            f"## {title}",
            "",
            "| Group | n | Hard violation | Fact recall | Proxy pass | Grammar Δ | Fallback | p50 ms |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ])
        for name, block in summary.get(group_key, {}).items():
            lines.append(
                f"| {name} | {block['n']} | {_fmt(block['hard_violation_rate'])} | "
                f"{_fmt(block['fact_recall'])} | {_fmt(block['proxy_pass_rate'])} | "
                f"{_fmt(block.get('grammar_error_delta'))} | "
                f"{_fmt(block['fallback_rate'])} | {_fmt(block['latency_ms_p50'])} |"
            )

    lines.extend([
        "",
        "## Caveats",
        "",
    ])
    lines.extend(f"- {item}" for item in summary.get("caveats", []))
    lines.append("")
    return "\n".join(lines)


def write_outputs(
    out_dir: Path,
    rows: list[dict[str, Any]],
    summary: dict[str, Any],
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "results.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "report.md").write_text(report_markdown(summary), encoding="utf-8")
