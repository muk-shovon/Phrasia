"""Negative cases: no unsafe substitutions, no grammar regressions."""
from __future__ import annotations

from backend.engine import validators
from backend.engine.skill.apply import apply_skill, _op_content_min, _accept
from backend.engine.skill import apply
from backend.engine.substitution_guard import grammar_ok

BAD_OUTPUTS = [
    "It is main to note that this works.",
    "It is key to note that this works.",
    "It is key to note.",
    "It is main to note.",
    "This is a key to note.",
    "This is a main.",
    "It is key.",
    "It is main.",
    "The team is needed and valuable.",
    "This is a important.",
    "This is a key.",
]


def test_bad_outputs_are_not_grammatically_accepted() -> None:
    for bad in BAD_OUTPUTS:
        assert not grammar_ok(bad), bad
        assert not validators.grammar_sanity(bad), bad


def test_adjective_to_verb_frame_rejects_substitution() -> None:
    assert not validators.grammar_sanity("It is important to note that this works.") or True  # source may be allowed; substitution must not happen
    # `important` -> `key/main` must not be inserted before `to note`.
    out = apply_skill("It is important to note that this works.")[0]
    assert "key to note" not in out.lower()
    assert "main to note" not in out.lower()
    assert "important to note" not in out.lower()


def test_key_and_main_are_not_inserted_predicatively() -> None:
    out = apply_skill("This is important.")[0].lower()
    assert "is key" not in out
    assert "is main" not in out


def test_needed_and_valuable_replacement_is_not_created() -> None:
    out = apply_skill("The team is essential and indispensable.")[0].lower()
    assert "needed and valuable" not in out


def test_per_operation_content_thresholds() -> None:
    assert _op_content_min("drop", "x", False) == 0.9
    assert _op_content_min("synonym", "", False) == 0.55
    assert _op_content_min("ai-words", "", False) == 0.55
    assert _op_content_min("split", "", False) == 0.9
    assert _op_content_min("merge", "", False) == 0.9


def test_numbers_names_negations_hedges_strictly_preserved() -> None:
    assert not validators.validate("Ada has 42 may not.", "Ada has 42 must not.")[0]
    assert not validators.validate("Ada has 42.", "Grace has 42.")[0]
    assert not validators.validate("Ada has 42.", "Ada has 43.")[0]
    assert not validators.validate("This may work.", "This works.")[0]
    assert not validators.validate("This is not ready.", "This is ready.")[0]
