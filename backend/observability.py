"""Observability: structured logs, request tracing, metrics and alerts.

Logs are single-line JSON on stdout (request id, user id, route, status,
duration) so they can be shipped to any collector. Distributed tracing is
enabled only when ``PHRASIA_OTLP_ENDPOINT`` is set and the OpenTelemetry
SDK is importable; otherwise the request-id correlation spans in the logs
are the trace. Metrics are computed from the request/job tables, and alert
rules are evaluated (deduplicated per hour) whenever the metrics endpoint
is read.
"""
from __future__ import annotations

import json
import logging
import os
import statistics
import time
from typing import Any

from backend.db import repository

logger = logging.getLogger("phrasia")


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:  # noqa: A003 - stdlib name
        payload: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created)),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info and record.exc_info[0] is not None:
            payload["error"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(_JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(os.environ.get("PHRASIA_LOG_LEVEL", "INFO").upper())


def log_event(message: str, level: int = logging.INFO, **fields: Any) -> None:
    logger.log(level, message, extra={"extra_fields": fields})


_tracer: Any = None


def setup_tracing() -> bool:
    """Initialize OTLP tracing when configured; return whether it is live."""
    global _tracer
    endpoint = os.environ.get("PHRASIA_OTLP_ENDPOINT", "").strip()
    if not endpoint or _tracer is not None:
        return _tracer is not None
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter,
        )
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=Resource.create({"service.name": "phrasia"}))
        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint))
        )
        trace.set_tracer_provider(provider)
        _tracer = trace.get_tracer("phrasia")
        log_event("tracing_enabled", endpoint=endpoint)
        return True
    except Exception as exc:  # exporter optional; logs still carry spans
        log_event("tracing_unavailable", level=logging.WARNING, error=str(exc))
        _tracer = None
        return False


def tracing_enabled() -> bool:
    return _tracer is not None


def start_span(name: str):
    """Start a request span when tracing is live; a no-op context otherwise."""
    if _tracer is None:
        from contextlib import nullcontext

        return nullcontext()
    return _tracer.start_as_current_span(name)


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return round(float(ordered[index]), 1)


def _pricing() -> tuple[float, float]:
    def read(name: str) -> float:
        try:
            return max(0.0, float(os.environ.get(name, "") or 0))
        except ValueError:
            return 0.0

    return (
        read("PHRASIA_COST_INPUT_PER_MILLION"),
        read("PHRASIA_COST_OUTPUT_PER_MILLION"),
    )


def _token_costs(results: list[dict[str, Any]]) -> tuple[float, int]:
    input_per_million, output_per_million = _pricing()
    priced_requests = 0
    total_cost = 0.0
    for result in results:
        stats = (result.get("meta") or {}).get("ai_stats") or {}
        if not isinstance(stats, dict):
            continue
        prompt = stats.get("prompt_tokens")
        completion = stats.get("completion_tokens")
        if prompt is None and completion is None:
            total = stats.get("total_tokens")
            if total is None:
                continue
            prompt, completion = int(total), 0
        priced_requests += 1
        total_cost += (int(prompt or 0) * input_per_million
                       + int(completion or 0) * output_per_million) / 1_000_000
    return total_cost, priced_requests


def evaluate_alerts(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """Record threshold breaches, deduplicated per rule per hour."""
    hour = time.strftime("%Y-%m-%dT%H", time.gmtime())
    fired: list[dict[str, Any]] = []

    def fire(rule: str, severity: str, message: str) -> None:
        key = f"{rule}:{hour}"
        if repository.add_alert(rule=rule, severity=severity, message=message,
                                dedupe_key=key):
            fired.append({"rule": rule, "severity": severity, "message": message})

    requests = int(snapshot.get("requests_total") or 0)
    error_rate = float(snapshot.get("error_rate") or 0.0)
    if requests >= 20 and error_rate > 0.05:
        fire("error_rate", "critical",
             f"Error rate {error_rate:.1%} over the window ({requests} requests).")
    queue_depth = int(snapshot.get("queue_depth") or 0)
    try:
        queue_limit = max(1, int(os.environ.get("PHRASIA_ALERT_QUEUE_DEPTH", "50")))
    except ValueError:
        queue_limit = 50
    if queue_depth > queue_limit:
        fire("queue_depth", "warning",
             f"Queue depth {queue_depth} exceeds {queue_limit}.")
    finished = int(snapshot.get("jobs_finished") or 0)
    fallback_rate = snapshot.get("fallback_rate")
    if finished >= 20 and fallback_rate is not None and float(fallback_rate) > 0.5:
        fire("fallback_rate", "warning",
             f"Local fallback rate {float(fallback_rate):.1%} over {finished} jobs.")
    violation_rate = snapshot.get("violation_rate")
    if finished >= 20 and violation_rate is not None and float(violation_rate) > 0.2:
        fire("violation_rate", "warning",
             f"Hard-violation rate {float(violation_rate):.1%} over {finished} jobs.")
    return fired


def metrics_snapshot(window_hours: float = 24.0) -> dict[str, Any]:
    now = time.time()
    since = now - max(0.01, float(window_hours)) * 3600
    logs = repository.recent_request_logs(since)
    durations = [float(row["duration_ms"]) for row in logs]
    errors = sum(1 for row in logs if int(row["status"]) >= 500)
    job_counts = repository.job_status_counts(since)
    finished = job_counts.get("done", 0) + job_counts.get("error", 0)
    results = repository.recent_finished_job_results(since)
    rule_results = 0
    violation_results = 0
    for result in results:
        meta = result.get("meta") or {}
        if str(meta.get("ai_mode") or "") == "rule":
            rule_results += 1
        validation = meta.get("validation") or {}
        if validation.get("hard_violations"):
            violation_results += 1
    total_cost, priced_requests = _token_costs(results)
    snapshot: dict[str, Any] = {
        "window_hours": window_hours,
        "requests_total": len(logs),
        "error_rate": round(errors / len(logs), 4) if logs else 0.0,
        "latency_ms": {
            "p50": _percentile(durations, 0.5),
            "p95": _percentile(durations, 0.95),
            "mean": round(statistics.fmean(durations), 1) if durations else None,
        },
        "queue_depth": int(job_counts.get("queued", 0) + job_counts.get("running", 0)),
        "jobs_by_status": job_counts,
        "jobs_finished": finished,
        "fallback_rate": round(rule_results / len(results), 4) if results else None,
        "violation_rate": (
            round(violation_results / len(results), 4) if results else None
        ),
        "cost": {
            "priced_requests": priced_requests,
            "total_usd": round(total_cost, 6) if priced_requests else None,
            "per_request_usd": (
                round(total_cost / priced_requests, 6) if priced_requests else None
            ),
            "pricing_configured": priced_requests > 0,
        },
        "tracing_enabled": tracing_enabled(),
    }
    snapshot["alerts_fired"] = evaluate_alerts(snapshot)
    return snapshot
