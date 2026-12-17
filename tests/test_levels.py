"""Phase 3: explicit edit levels 1-10."""
from __future__ import annotations

import pytest

from backend import levels
from backend.core import humanizer
from backend.engine import sentences as sentence_engine
from eval.levels import _monotonicity, structural_change_rate, substitution_rate

SAMPLE = (
    "Furthermore, it is important to note that the team made a decision "
    "to utilize a very new method. The results were very good."
)


def _tokens(text: str) -> list[str]:
    return [w.strip(".,!?").lower() for w in text.split() if w.strip(".,!?")]


def test_level_table_targets_are_monotonic_and_valid() -> None:
    table = levels.validate()
    assert table["shipped"] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert table["unshipped"] == [9, 10]
    specs = [levels.get(n) for n in range(1, 11)]
    for field in ("max_sentences_restructured_pct", "lexical_substitution_rate",
                  "burstiness_target_cv", "restructure_bias"):
        values = [getattr(spec, field) for spec in specs]
        assert values == sorted(values), field
    for spec in specs:
        assert spec.label
        assert spec.description
        assert spec.allowed_rules
        assert 0 < spec.meaning_damage_threshold <= 1
        assert 0 < spec.min_fact_recall <= 1
    # Level 9/10 are defined and measurable, but not shipped.
    assert levels.get(9).shipped is False
    assert levels.get(10).shipped is False
    assert levels.get(9).unshipped_reason
    assert levels.get(10).unshipped_reason


def test_level_prompt_brief_carries_numbers_not_adjectives() -> None:
    brief = levels.get(5).prompt_brief()
    assert "55%" in brief
    assert "10%" in brief
    assert "limited" in brief
    assert "sentence_merge" in brief


def test_levels_api_offers_shipped_levels_only(client) -> None:
    response = client.get("/api/levels")
    assert response.status_code == 200
    body = response.json()
    assert [item["level"] for item in body["levels"]] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert body["unshipped"] == [9, 10]
    assert body["default"] == levels.default_level()


def test_level_one_keeps_every_word_and_level_five_rewrites(monkeypatch) -> None:
    monkeypatch.setenv("PHRASIA_GROQ", "off")
    minimal = humanizer.humanize(SAMPLE, level=1)
    assert _tokens(minimal["text"]) == _tokens(SAMPLE)
    assert minimal["meta"]["level"] == 1

    standard = humanizer.humanize(SAMPLE, level=5)
    assert _tokens(standard["text"]) != _tokens(SAMPLE)
    assert standard["meta"]["level"] == 5
    assert standard["meta"]["level_targets"]["level"] == 5


def test_unshipped_level_is_refused_unless_explicitly_allowed(monkeypatch) -> None:
    monkeypatch.setenv("PHRASIA_GROQ", "off")
    with pytest.raises(ValueError, match="not shipped"):
        humanizer.humanize(SAMPLE, level=9)
    allowed = humanizer.humanize(SAMPLE, level=9, allow_unshipped_level=True)
    assert allowed["meta"]["level"] == 9


def test_legacy_strength_still_maps_to_a_level() -> None:
    assert levels.for_strength("light").level == 2
    assert levels.for_strength("standard").level == 5
    assert levels.for_strength("deep").level == 8


def test_substitution_and_structural_rates_measure_output_not_intent() -> None:
    assert substitution_rate("the cat sat", "the cat sat") == 0.0
    assert substitution_rate("the cat sat", "the dog sat") > 0.0
    result = {
        "result": {
            "text": "The dog sat down.",
            "alignment": [
                {"source_text": "The cat sat.", "output_text": "The dog sat down."},
                {"source_text": "It purred.", "output_text": "It purred."},
            ],
        }
    }
    # One of two aligned sentences gained words (insertion).
    assert structural_change_rate(result) == 0.5


def test_monotonicity_helper_flags_drops() -> None:
    def block(level: int, restructured: float, substitution: float, cv: float):
        return {"level": level, "measured": {
            "restructured_rate": restructured,
            "substitution_rate": substitution,
            "burstiness_cv": cv,
        }}

    good = _monotonicity([block(1, 0.0, 0.0, 0.15), block(5, 0.5, 0.1, 0.3)])
    assert good["passed"] is True
    bad = _monotonicity([block(1, 0.4, 0.1, 0.3), block(5, 0.1, 0.1, 0.3)])
    assert bad["passed"] is False
    assert bad["restructured_rate"]["drops"]


def test_sentence_splitting_supports_long_documents() -> None:
    pieces = sentence_engine.texts("One here. Two there? Three everywhere!")
    assert len(pieces) == 3
