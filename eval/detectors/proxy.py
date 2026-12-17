"""Built-in local pattern-signal adapter."""

from __future__ import annotations

from typing import Any

from backend.engine import proxy as engine_proxy
from backend.engine.skill import scan as skill_scan


class ProxyDetector:
    name = "internal_proxy"
    kind = "heuristic_signal"

    def __init__(self, threshold: float = 40.0) -> None:
        self.threshold = float(threshold)

    def detect(self, text: str) -> dict[str, Any]:
        result = engine_proxy.score(text)
        score = float(result.get("score", 0.0))
        try:
            patterns = len(skill_scan.scan(text or ""))
        except Exception:
            patterns = 0
        return {
            "name": self.name,
            "kind": self.kind,
            "score": round(score, 2),
            "threshold": self.threshold,
            "passed": score <= self.threshold,
            "patterns": patterns,
            "note": (
                "Local heuristic pattern signal, not a commercial detector "
                "score or an authorship verdict."
            ),
        }
