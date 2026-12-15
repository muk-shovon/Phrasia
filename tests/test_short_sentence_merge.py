"""STEP 4(d): short adjacent sentences merge only when the subject is shared."""
from __future__ import annotations

import pytest

from backend.engine import humanize, meaning, operations, validators
from backend.engine.operations import split_merge
from backend.engine.operations.base import Context


def test_shared_subject_is_kept_once() -> None:
    source = "The team is ready. The team rested."
    context = Context(following="The team rested.", next_core="The team rested.")
    candidates = split_merge.merge(source.split(". ")[0] + ".", context)
    assert [candidate.text for candidate in candidates] == ["The team is ready and rested."]
    candidate = candidates[0]
    assert candidate.operation == "merge"
    assert candidate.risk == 1
    assert validators.preserve_voice(source, candidate.text)
    assert meaning.check(source, candidate.text)[0]
    assert validators.validate(
        source, candidate.text, content_min=0.75, length_min=0.6, length_max=1.2
    )[0]


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        (
            "Employees shared notes.",
            "Employees planned.",
            "Employees shared notes and planned.",
        ),
        (
            "The plans are clear.",
            "The plans are cheap.",
            "The plans are clear and cheap.",
        ),
        (
            "The costs rise.",
            "The costs fall.",
            "The costs rise and fall.",
        ),
    ],
)
def test_merges_two_word_predicates_and_plural_subjects(first: str, second: str, expected: str) -> None:
    context = Context(following=second, next_core=second)
    candidates = split_merge.merge(first, context)
    assert expected in [candidate.text for candidate in candidates]


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ("The plan is clear.", "", "missing_adjacent_sentence"),
        ("The plan is clear.", "Is the team ready?", "question"),
        ("The plan is clear.", "The team is ready.", "different_subject"),
        ("Short.", "The team is ready.", "no_shared_subject"),
        ("The tool may be cheap.", "The tool may be slow.", "meaning_sensitive"),
        ("The tool is not cheap.", "The tool is slow.", "meaning_sensitive"),
        ("The tool is always cheap.", "The tool is slow.", "meaning_sensitive"),
        ("The tool is [PHRASIA_PROTECT_1] cheap.", "The tool is slow.", "protected_token"),
    ],
)
def test_unsafe_or_meaning_needed_pairs_are_refused(first: str, second: str, expected: str) -> None:
    context = Context(following=second, next_core=second)
    assert expected in split_merge.guard_reasons(first, second, context)
    assert split_merge.merge(first, context) == []


def test_merge_is_registered_and_reachable() -> None:
    source = "The report was brief."
    context = Context(following="The report was clear.", next_core="The report was clear.")
    assert operations.apply_operation("merge", source, context)
    assert "merge" in operations.OPERATIONS
    assert any(
        candidate.operation == "merge"
        for candidate in operations.candidates(source, context)
    )


def test_rewrite_merges_once_without_duplicating_the_predicate() -> None:
    source = "The team is ready. The team rested."
    result = humanize.rewrite(source, intensity="heavy", strength="heavy")
    assert result["text"] == "The team is ready and rested."
    assert len(result["records"]) == 1
    assert result["records"][0]["source_ids"] == [1, 2]
    assert "rested and rested" not in result["text"]


def test_rewrite_does_not_merge_when_content_is_meaning_sensitive() -> None:
    source = "The tool may be cheap. The tool may be slow."
    result = humanize.rewrite(source, intensity="heavy", strength="heavy")
    assert "may" in result["text"]
    assert result["text"].count("may") == 2
    assert "cheap and slow" not in result["text"]
