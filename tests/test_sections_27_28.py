"""Pattern catalog sections 27-28, no voice change, no runtime network."""
from __future__ import annotations

import json
from pathlib import Path

from backend.engine.skill import scan

ROOT = Path(__file__).resolve().parents[1]


def test_sections_27_28_present() -> None:
    assert scan.sections() == list(range(1, 29))
    assert scan.section_name(27) == "Flat generic AI register"
    assert scan.section_name(28) == "Rhetoric and rhythm tells"
    rows = json.loads((ROOT / "backend/engine/data/ai_patterns.json").read_text(encoding="utf-8"))
    sections = {int(r["section"]) for r in rows}
    assert 27 in sections and 28 in sections


def test_passive_is_flagged_not_converted() -> None:
    source = "The report was written by Ada."
    tells = scan.scan(source, {"replace_dashes": True, "straight_quotes": True}, gated=False)
    assert any(t["id"] == "passive-by" for t in tells)
