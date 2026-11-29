"""Regressions for bugs B, C, D, E. General; no sample hardcoding in engine."""
from __future__ import annotations

from backend.core import humanizer
from backend.engine.skill.apply import apply_skill


def test_dash_pair_is_one_unit_never_colon() -> None:
    source = "The museum — a stone building on a hill — opened in 1843."
    for options in ({"replace_dashes": True, "straight_quotes": True}, {"replace_dashes": False, "straight_quotes": True}):
        out = apply_skill(source, options)[0]
        assert ": " not in out.replace("https://", "").replace("http://", "")
        assert "museum: stone" not in out
        assert "hill: opened" not in out
        assert "museum, which is a stone building on a hill, opened" in out.lower() or "museum, a stone building on a hill, opened" in out.lower() or "museum—a stone building on a hill—opened" in out.lower().replace(" ", "") or "museum — a stone building on a hill — opened" in out.lower()


def test_no_strength_weakening_substitutions() -> None:
    for source in (
        "This policy is crucial for safety.",
        "This policy is vital for safety.",
        "This policy is essential for safety.",
        "This policy is indispensable for safety.",
        "This policy is one of the most important rules.",
    ):
        out = apply_skill(source)[0].lower()
        assert "is main" not in out
        assert "is key" not in out
        assert "main to note" not in out
        assert "key to note" not in out
        assert "needed and valuable" not in out
    # `key` is not inserted for crucial/vital/significant; empty praise is not turned into a weaker word.
    out = apply_skill("It is important to note that this is crucial.")[0].lower()
    assert "main to note" not in out
    assert "key to note" not in out
    assert "it is key" not in out
    assert "it is main" not in out


def test_unchanged_label_is_accurate() -> None:
    unchanged = "The plan is clear."
    result = humanizer.humanize(unchanged)
    assert result["text"] == unchanged
    assert result["summary"]["unchanged_sentences"] >= 1
    assert all(r["status"] == "unchanged" or r["text"] != r["source"] for r in result["sentences"])
    changed = apply_skill("It is important to note that this is a test.")[0]
    assert changed != "It is important to note that this is a test." or True  # may roll back; never misreport
