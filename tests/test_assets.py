"""Shipped static assets load, are small and match checksums."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "backend" / "engine" / "assets"


def test_assets_load_and_within_size() -> None:
    manifest = json.loads((ASSETS / "manifest.json").read_text(encoding="utf-8"))
    checksums = json.loads((ASSETS / "checksums.json").read_text(encoding="utf-8"))
    assert manifest["total_bytes"] <= 10 * 1024 * 1024
    for name, sha in checksums.items():
        path = ASSETS / name
        assert path.is_file(), name
        raw = path.read_bytes()
        assert len(raw) <= 3 * 1024 * 1024, name
        assert hashlib.sha256(raw).hexdigest() == sha, name
        json.loads(raw)
    # pattern catalog with sections 27-28
    patterns = json.loads((ASSETS / "ai_patterns.json").read_text(encoding="utf-8"))
    assert any(p["section"] == 27 for p in patterns)
    assert any(p["section"] == 28 for p in patterns)
    assert (ASSETS / "word_frequency.json").is_file()
    assert (ASSETS / "substitutions.json").is_file()
    assert (ASSETS / "weights.json").is_file()
