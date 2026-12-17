"""Calibrated style-signal detector.

Public entry points:
    predict(text) -> dict      # detector interface, see base.StylePrediction
    get_detector() -> Detector # cached instance
"""

from __future__ import annotations

from backend.detector.model import StyleSignalDetector, get_detector, predict

__all__ = ["StyleSignalDetector", "get_detector", "predict"]
