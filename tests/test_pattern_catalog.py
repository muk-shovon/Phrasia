"""Catalog metadata and gating for the A-F writing-pattern groups."""
from __future__ import annotations

import json
from pathlib import Path

from backend.engine.skill import scan

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "backend" / "engine" / "data" / "ai_patterns.json"

SECTION_GROUP: dict[int, str] = {
    **{section: "A" for section in range(1, 6)},
    **{section: "B" for section in range(6, 12)},
    **{section: "C" for section in range(12, 19)},
    **{section: "D" for section in range(19, 22)},
    **{section: "E" for section in range(22, 26)},
    26: "F",
}
REQUIRED_FIELDS = {
    "section", "id", "group", "name", "strength", "gating", "tier",
    "kind", "pattern", "action", "handler", "alternatives",
    "meaning_risk", "skip_contexts", "hint",
}
HANDLERS = {"replace", "drop", "restructure", "review-only"}


def _rows() -> list[dict[str, object]]:
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def _ids(text: str, **options: bool) -> set[str]:
    return {tell["id"] for tell in scan.scan(text, options or None)}


def test_every_entry_has_group_gating_alternatives_risk_and_handler() -> None:
    rows = _rows()
    assert {int(row["section"]) for row in rows} == set(range(1, 29))
    for row in rows:
        assert REQUIRED_FIELDS <= set(row)
        assert row["group"] in set("ABCDEF")
        assert row["tier"] in {"A", "B", "C"}
        assert row["gating"] in {"strong", "weak_alone"}
        assert isinstance(row["alternatives"], list) and row["alternatives"]
        assert all(isinstance(item, str) and item.strip() for item in row["alternatives"])
        assert isinstance(row["meaning_risk"], int)
        assert 0 <= int(row["meaning_risk"]) <= 3
        assert row["handler"] in HANDLERS
        if int(row["section"]) <= 26:
            assert row["group"] == SECTION_GROUP[int(row["section"])]


def test_catalog_gating_matches_scanner_gate() -> None:
    for row in _rows():
        if row["gating"] == "weak_alone":
            assert row["strength"] == "weak"
        else:
            assert row["strength"] in {"strong", "normal"}


def test_passive_and_borrowed_authority_stay_review_only() -> None:
    by_id = {row["id"]: row for row in _rows()}
    for item_id in ("passive-needed", "passive-by", "borrowed-authority"):
        assert by_id[item_id]["handler"] == "review-only"
        assert by_id[item_id]["meaning_risk"] == 3


def test_strong_tell_fires_on_one_sighting() -> None:
    assert "staged-opener" in _ids("Let's dive in. The plan is clear.", replace_dashes=False)


def test_weak_alone_tells_wait_for_another_tell_in_the_passage() -> None:
    alone = _ids("The report is high-quality.", replace_dashes=False)
    assert "hyphen-after-verb" not in alone

    clustered = _ids(
        "The report is high-quality. It could potentially work. She said \u201cyes\u201d.",
        replace_dashes=False,
    )
    assert {"hyphen-after-verb", "qualifier-stack", "curly-quotes"} <= clustered


def test_dashes_are_weak_alone_but_explicit_user_option_overrides() -> None:
    by_id = {row["id"]: row for row in _rows()}
    assert by_id["dashes"]["gating"] == "weak_alone"
    source = "The policy \u2014 announced today \u2014 starts Friday."
    assert "dashes" not in _ids(source, replace_dashes=False)
    assert "dashes" in _ids(source, replace_dashes=True)
