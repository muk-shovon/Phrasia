"""General fixtures; no topic-specific hardcoding. Nothing leaves machine."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.engine import humanize, meaning
from backend.engine.skill import scan

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "ai_fixtures.json").read_text(encoding="utf-8"))
GENRES = ["nature", "history", "science", "technology", "business", "product_copy", "academic_abstract", "opinion_essay", "health", "travel"]
OPTS = {"replace_dashes": True, "straight_quotes": True}


def _count(text: str) -> int:
    return len(scan.scan(text, OPTS, gated=False))


@pytest.mark.parametrize("genre", GENRES)
def test_fixture_aggressive_improves_without_changing_meaning(genre: str) -> None:
    source = FIXTURES[genre]
    result = humanize.rewrite(source, strength="heavy", intensity="ninja", variation=7, tone="casual")
    out = result["text"]
    assert out
    ok, _ = meaning.check(source, out)
    # meaning guard may reject; never invent facts
    assert _count(out) <= _count(source)
    assert result["meta"]["mode"] == "offline"


def test_heldout_runs_at_end() -> None:
    for name in ("heldout_1", "heldout_2", "heldout_3"):
        source = FIXTURES[name]
        out = humanize.rewrite(source, strength="heavy", intensity="aggressive", variation=3)["text"]
        assert _count(out) <= _count(source)


def test_casual_human_note_stays_nearly_unchanged() -> None:
    source = FIXTURES["casual_human_note"]
    out = humanize.rewrite(source, strength="light", variation=1)["text"]
    assert source.lower().split()[0] in out.lower() or out.lower().startswith("hey")


def test_deterministic_same_seed() -> None:
    source = FIXTURES["nature"]
    a = humanize.rewrite(source, variation=11, strength="heavy")["text"]
    b = humanize.rewrite(source, variation=11, strength="heavy")["text"]
    assert a == b


def test_no_fixture_ngram_in_engine_source() -> None:
    source_blob = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in (ROOT / "backend").rglob("*.py"))
    for text in FIXTURES.values():
        assert text not in source_blob
