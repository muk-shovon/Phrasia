"""Detector adapter interface.

The built-in adapter is Phrasia's local heuristic pattern signal. It is not a
commercial detector and must never be presented as an authorship verdict.
External adapters are opt-in and must return a probability, not a hard 0/100
verdict.
"""

from __future__ import annotations

from typing import Any, Protocol


class Detector(Protocol):
    name: str
    kind: str

    def detect(self, text: str) -> dict[str, Any]: ...
