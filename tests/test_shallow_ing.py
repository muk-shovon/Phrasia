"""STEP 4(e): shallow -ing tails keep their facts and the same subject."""
from __future__ import annotations

import pytest

from backend.engine import humanize, meaning, operations, validators
from backend.engine.operations import participial, shallow_ing
from backend.engine.operations.base import Context

SINGULAR = "The policy cuts costs, highlighting a 2024 gap."
PLURAL = "The policies cut costs, emphasizing a 2024 gap."
CONTRIBUTING = "The grant expands access, contributing to 2024 coverage."


def test_same_subject_split_and_relative_are_offered() -> None:
    candidates = shallow_ing.apply(SINGULAR, Context())
    assert [candidate.text for candidate in candidates] == [
        "The policy cuts costs. The policy highlights a 2024 gap.",
        "The policy, which highlights a 2024 gap, cuts costs.",
    ]
    for candidate in candidates:
        assert candidate.operation == "shallow_ing"
        assert candidate.risk == 1
        assert "2024" in candidate.text
        assert validators.validate(SINGULAR, candidate.text, length_max=1.4)[0]
        assert validators.preserve_voice(SINGULAR, candidate.text)
        assert meaning.check(SINGULAR, candidate.text)[0]
        assert not shallow_ing._new_tell(SINGULAR, candidate.text)


def test_plural_subject_uses_plural_verb() -> None:
    candidates = shallow_ing.apply(PLURAL, Context())
    assert (
        "The policies cut costs. The policies emphasize a 2024 gap."
        in [candidate.text for candidate in candidates]
    )
    assert "which emphasize" in candidates[-1].text
    assert "which emphasizes" not in candidates[-1].text


def test_multiword_marker_keeps_its_particle() -> None:
    candidates = shallow_ing.apply(CONTRIBUTING, Context())
    assert (
        "The grant expands access. The grant contributes to 2024 coverage."
        in [candidate.text for candidate in candidates]
    )
    assert "which contributes to 2024 coverage" in candidates[-1].text


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("The plan is clear.", "not_shallow_ing"),
        ("Cost, highlighting the risk.", "no_clear_subject"),
        ("The team works, highlighting [PHRASIA_PROTECT_1].", "protected_token"),
        ("The rule was changed, highlighting a 2024 gap.", "passive_main"),
        ("The report cites Dana, highlighting her 2024 finding.", "competing_reference"),
        (
            "The policy cuts costs, highlighting a gap in the 2024 report that the committee has not yet explained to anyone in the agency after several meetings.",
            "bad_tail",
        ),
    ],
)
def test_unsafe_or_ambiguous_tails_are_refused(source: str, expected: str) -> None:
    assert expected in shallow_ing.guard_reasons(source, Context())
    assert shallow_ing.apply(source, Context()) == []


def test_generic_participial_defers_to_the_shallow_operation() -> None:
    assert participial.apply(SINGULAR, Context()) == []
    assert participial.apply(PLURAL, Context()) == []


def test_operation_is_registered_and_reachable() -> None:
    assert operations.apply_operation("shallow_ing", SINGULAR, Context())
    assert "shallow_ing" in operations.OPERATIONS
    assert any(
        candidate.operation == "shallow_ing"
        for candidate in operations.candidates(SINGULAR, Context())
    )


def test_rewrite_keeps_the_abstract_tail_fact_and_removes_the_tell() -> None:
    result = humanize.rewrite(SINGULAR, intensity="heavy", strength="heavy")
    assert result["text"] == "The policy, which highlights a 2024 gap, cuts costs."
    assert "2024" in result["text"]
    assert "shallow-ing" not in set(result["meta"]["surviving_tells"])


def test_rewrite_leaves_an_ambiguous_tail_alone() -> None:
    source = "The report cites Dana, highlighting her 2024 finding."
    result = humanize.rewrite(source, intensity="heavy", strength="heavy")
    assert result["text"] == source
    assert "shallow-ing" in set(result["meta"]["surviving_tells"])
