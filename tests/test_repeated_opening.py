"""STEP 4(a): repeated sentence openings are varied safely."""
from __future__ import annotations

import pytest

from backend.engine import humanize, meaning, operations, validators
from backend.engine.operations import repeated_opening
from backend.engine.operations.base import Context
from backend.engine.skill import scan as scanner

OPTIONS = {"replace_dashes": True, "straight_quotes": True}


def test_positive_variation_keeps_content_voice_and_numbers() -> None:
    source = "The 2024 tool may not be cheap."
    context = Context(previous="The 2024 tool is fast.")
    candidates = repeated_opening.apply(source, context)
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.text == "Also, the 2024 tool may not be cheap."
    assert candidate.operation == "repeated_opening"
    assert candidate.risk == 1
    assert validators.preserve_voice(source, candidate.text)
    assert meaning.check(source, candidate.text)[0]
    assert validators.validate(source, candidate.text, content_min=0.9, length_max=1.4)[0]
    for token in ("2024", "may", "not"):
        assert token in candidate.text


@pytest.mark.parametrize(
    ("source", "previous", "expected"),
    [
        ("The tool is cheap.", "", "missing_adjacent_sentence"),
        ("The tool is cheap.", "The team is ready.", "not_repeated_opening"),
        ("Dana wins.", "Dana leads.", "too_short"),
        ("Is the tool cheap?", "Is the tool fast.", "question"),
        ("Is the tool cheap?", "Is the tool fast!", "question"),
        ("- The tool is cheap.", "The tool is fast.", "protected_or_list_item"),
        ("Also the tool is cheap.", "Also the tool is fast.", "already_marked"),
        ("The tool is cheap. The tool is small.", "The tool is fast.", "not_single_sentence"),
    ],
)
def test_negative_preconditions(source: str, previous: str, expected: str) -> None:
    context = Context(previous=previous)
    assert expected in repeated_opening.guard_reasons(source, context)
    assert repeated_opening.apply(source, context) == []


def test_question_in_previous_sentence_is_rejected() -> None:
    context = Context(previous="Was the tool fast?")
    assert "previous_question" in repeated_opening.guard_reasons(
        "Was the tool cheap.", context
    )
    assert repeated_opening.apply("Was the tool cheap.", context) == []


def test_variation_removes_repeated_opening_tell() -> None:
    units = ["The tool is fast.", "The tool is cheap.", "The tool is small."]
    rebuilt = [units[0]]
    for current, previous in zip(units[1:], units[:-1]):
        candidates = repeated_opening.apply(current, Context(previous=previous))
        rebuilt.append(candidates[0].text if candidates else current)
    result = " ".join(rebuilt)
    assert result == (
        "The tool is fast. Also, the tool is cheap. Also, the tool is small."
    )
    assert "repeated-openings" not in {
        str(tell["id"]) for tell in scanner.scan(result, OPTIONS, gated=False)
    }


def test_operation_is_registered_and_reachable() -> None:
    source = "The tool is cheap."
    context = Context(previous="The tool is fast.")
    assert operations.apply_operation("repeated_opening", source, context)
    assert operations.apply_operation("vary_opening", source, context)
    assert "repeated_opening" in operations.OPERATIONS
    assert any(
        candidate.operation == "repeated_opening"
        for candidate in operations.candidates(source, context)
    )


def test_rewrite_never_leaves_a_repeated_opening_tell() -> None:
    source = "The tool is fast. The tool is cheap. The tool is small."
    result = humanize.rewrite(source, intensity="heavy", strength="heavy")
    assert "repeated-openings" not in set(result["meta"]["surviving_tells"])
