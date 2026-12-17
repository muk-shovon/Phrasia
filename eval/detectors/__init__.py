"""Detector registry. External adapters are off unless explicitly enabled."""

from __future__ import annotations

from typing import Any

from eval.detectors.external import HttpDetector
from eval.detectors.proxy import ProxyDetector


def load_detectors(config: dict[str, Any]) -> list[Any]:
    detectors: list[Any] = [
        ProxyDetector(float(config.get("proxy_pass_threshold", 40.0)))
    ]
    for item in config.get("external_detectors") or []:
        if not isinstance(item, dict) or not item.get("enabled"):
            continue
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        detectors.append(
            HttpDetector(
                name=str(item.get("name") or "external"),
                url=url,
                threshold=float(item.get("threshold", 0.5)),
                timeout=float(item.get("timeout_seconds", 20)),
            )
        )
    return detectors
