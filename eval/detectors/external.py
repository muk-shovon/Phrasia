"""Opt-in external detector adapter.

Configured with a URL that accepts ``{"text": "..."}`` and returns
``{"probability": 0..1, "confidence": 0..1}``. The adapter refuses hard
0-100 verdicts: if the endpoint only returns a hard label, it is reported as
unavailable instead of inventing a probability.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any


class HttpDetector:
    kind = "external_probability"

    def __init__(
        self,
        *,
        name: str,
        url: str,
        threshold: float = 0.5,
        timeout: float = 20.0,
    ) -> None:
        self.name = name
        self.url = url
        self.threshold = float(threshold)
        self.timeout = float(timeout)

    def detect(self, text: str) -> dict[str, Any]:
        request = urllib.request.Request(
            self.url,
            data=json.dumps({"text": text}).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "PhrasiaEval/0.1"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("non-object response")
            value = data.get("probability")
            if value is None:
                raise ValueError("missing probability")
            probability = float(value)
            if not 0.0 <= probability <= 1.0:
                raise ValueError("probability outside 0..1")
            confidence = data.get("confidence")
            confidence_value = float(confidence) if confidence is not None else None
            return {
                "name": self.name,
                "kind": self.kind,
                "available": True,
                "probability": round(probability, 4),
                "confidence": (
                    round(confidence_value, 4) if confidence_value is not None else None
                ),
                "threshold": self.threshold,
                "passed": probability < self.threshold,
            }
        except Exception as exc:
            return {
                "name": self.name,
                "kind": self.kind,
                "available": False,
                "reason": str(exc),
            }
