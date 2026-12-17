"""Meaning-preservation metrics built on Phrasia's fact ledger.

The core metrics are local and deterministic. Embedding similarity and NLI
entailment are optional adapters; they stay disabled and report
``available: false`` unless an endpoint is explicitly configured. Nothing is
scaled to a commercial detector.
"""

from __future__ import annotations

import json
import math
import re
import urllib.request
from collections import Counter
from typing import Any

from backend.core import fact_ledger

_WORD = re.compile(r"[a-z0-9']+")

FactKey = tuple[str, str]


def _normalise(value: object) -> str:
    return " ".join(str(value).replace("“", '"').replace("”", '"').split()).lower()


def fact_units(ledger: fact_ledger.FactLedger) -> Counter[FactKey]:
    """A multiset of checkable facts in a ledger.

    Relations are included only at medium/high confidence. Tokens, sequences
    and soft style counters stay out: they are not facts.
    """
    units: Counter[FactKey] = Counter()
    for kind in ("numbers", "percentages", "currencies", "units", "dates", "times", "urls"):
        for value in getattr(ledger, kind, []) or []:
            units[(kind, _normalise(value))] += 1
    for span in ledger.protected_spans:
        units[(f"protected:{span.kind}", _normalise(span.text))] += 1
    for name in ledger.names:
        units[("name", _normalise(name))] += 1
    for action in ledger.actions:
        units[("action", _normalise(action))] += 1
    for kind in ("negations", "modals", "quantifiers", "hedges"):
        for value, count in getattr(ledger, kind, Counter()).items():
            units[(kind, _normalise(value))] += int(count)
    for marker in ledger.temporal_markers:
        units[("temporal", _normalise(marker))] += 1
    for relation in ledger.relations:
        if relation.confidence == "low":
            continue
        units[
            (
                "relation",
                f"{_normalise(relation.subject)}|"
                f"{_normalise(relation.action)}|{_normalise(relation.object)}",
            )
        ] += 1
    return units


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def ledger_metrics(source: str, candidate: str) -> dict[str, Any]:
    """Recall/precision plus hard and soft violation counts."""
    source_ledger = fact_ledger.build_fact_ledger(source)
    candidate_ledger = fact_ledger.build_fact_ledger(candidate)
    source_facts = fact_units(source_ledger)
    candidate_facts = fact_units(candidate_ledger)
    matched = sum((source_facts & candidate_facts).values())
    try:
        issues = fact_ledger.validate(source, candidate)
    except Exception as exc:  # pragma: no cover - defensive
        return {
            "hard": None,
            "soft": None,
            "hard_codes": [],
            "soft_codes": [],
            "fact_recall": None,
            "fact_precision": None,
            "source_facts": sum(source_facts.values()),
            "candidate_facts": sum(candidate_facts.values()),
            "error": f"fact ledger failed: {exc}",
        }
    hard = [issue for issue in issues if issue.severity == "hard"]
    soft = [issue for issue in issues if issue.severity == "soft"]
    return {
        "hard": len(hard),
        "soft": len(soft),
        "hard_codes": sorted({issue.code for issue in hard}),
        "soft_codes": sorted({issue.code for issue in soft}),
        "fact_recall": _ratio(matched, sum(source_facts.values())),
        "fact_precision": _ratio(matched, sum(candidate_facts.values())),
        "source_facts": sum(source_facts.values()),
        "candidate_facts": sum(candidate_facts.values()),
    }


def lexical_cosine(source: str, candidate: str) -> float | None:
    """Cheap token-frequency cosine, explicitly not an embedding metric."""
    left = Counter(_WORD.findall(source.lower()))
    right = Counter(_WORD.findall(candidate.lower()))
    if not left or not right:
        return None
    common = set(left) | set(right)
    numerator = sum(left[word] * right[word] for word in common)
    left_norm = math.sqrt(sum(value * value for value in left.values()))
    right_norm = math.sqrt(sum(value * value for value in right.values()))
    if not left_norm or not right_norm:
        return None
    return round(numerator / (left_norm * right_norm), 4)


def _post_json(url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "PhrasiaEval/0.1"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.loads(response.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("adapter returned a non-object JSON body")
    return data


def semantic_metrics(
    source: str,
    candidate: str,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Optional embedding/NLI adapters. Disabled by default, never guessed."""
    config = config or {}
    timeout = float(config.get("timeout_seconds", 20))
    result: dict[str, Any] = {
        "available": False,
        "embedding_similarity": None,
        "nli_entailment": None,
        "lexical_similarity": None,
        "reasons": [],
    }
    if config.get("lexical_similarity"):
        result["lexical_similarity"] = lexical_cosine(source, candidate)

    embedding_url = str(config.get("embedding_url") or "").strip()
    if embedding_url:
        try:
            data = _post_json(
                embedding_url,
                {"source": source, "candidate": candidate, "task": "embedding"},
                timeout,
            )
            value = data.get("similarity")
            if value is None:
                raise ValueError("missing similarity")
            value = float(value)
            if not 0.0 <= value <= 1.0:
                raise ValueError("similarity outside 0..1")
            result["embedding_similarity"] = round(value, 4)
            result["embedding_model"] = str(data.get("model") or "")
            result["available"] = True
        except Exception as exc:
            result["reasons"].append(f"embedding adapter unavailable: {exc}")

    nli_url = str(config.get("nli_url") or "").strip()
    if nli_url:
        try:
            data = _post_json(
                nli_url,
                {"source": source, "candidate": candidate, "task": "nli"},
                timeout,
            )
            value = data.get("entailment")
            if value is None:
                raise ValueError("missing entailment")
            value = float(value)
            if not 0.0 <= value <= 1.0:
                raise ValueError("entailment outside 0..1")
            result["nli_entailment"] = round(value, 4)
            result["nli_label"] = str(data.get("label") or "")
            result["available"] = True
        except Exception as exc:
            result["reasons"].append(f"NLI adapter unavailable: {exc}")
    return result


def meaning_metrics(
    source: str,
    candidate: str,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    metrics = ledger_metrics(source, candidate)
    metrics.update(semantic_metrics(source, candidate, config))
    return metrics
