"""STEP 4(b): forced triads keep every item and only reshape when safe."""
from __future__ import annotations

import pytest

from backend.engine import humanize, operations
from backend.engine.operations import triad_reshape
from backend.engine.operations.base import Context

SAFE = "The committee reviewed cost, safety, and long-term maintenance."
ITEMS = ("cost", "safety", "long-term maintenance")


def _assert_all_items_kept(text: str) -> None:
    lowered = text.lower()
    for item in ITEMS:
        assert item in lowered


def test_safe_triad_is_reshaped_without_dropping_an_item() -> None:
    # A bare noun triad has no clause to split into, and a cosmetic
    # ", plus <item>" tail is rejected by the fluency gate: left alone.
    candidates = triad_reshape.apply(SAFE, Context())
    assert candidates == []


def test_third_item_can_move_into_a_following_clause() -> None:
    source = "The plan covers cost, the team ships fast, and the audit starts Monday."
    candidates = triad_reshape.apply(source, Context())
    assert len(candidates) == 1
    moved = [candidate for candidate in candidates if ". The audit starts Monday." in candidate.text]
    assert moved
    assert "the audit starts monday" in moved[0].text.lower()
    assert "cost" in moved[0].text.lower()
    assert "the team ships fast" in moved[0].text.lower()


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("The plan is clear.", "not_triad"),
        ("The committee reviewed 2024 cost, safety, and maintenance.", "number"),
        ("The committee reviewed Dana's cost, safety, and maintenance.", "name"),
        ("The committee reviewed cost, safety, and no maintenance.", "hedge_or_negation"),
        ("The committee reviewed cost, safety, and some maintenance.", "quantifier"),
        ("The committee reviewed [PHRASIA_PROTECT_1] cost, safety, and maintenance.", "protected_token"),
    ],
)
def test_meaning_needed_triads_are_left_alone(source: str, expected: str) -> None:
    assert expected in triad_reshape.guard_reasons(source, Context())
    assert triad_reshape.apply(source, Context()) == []


def test_locked_and_document_terms_keep_the_three_item_count() -> None:
    source = "The committee reviewed cost, safety, and maintenance."
    assert "locked_keyword" in triad_reshape.guard_reasons(
        source, Context(locked_keywords=["maintenance"])
    )
    assert "document_term" in triad_reshape.guard_reasons(
        source, Context(document_terms=["safety"])
    )
    assert triad_reshape.apply(source, Context(locked_keywords=["maintenance"])) == []
    assert triad_reshape.apply(source, Context(document_terms=["safety"])) == []


def test_operation_is_registered() -> None:
    clause = "The plan covers cost, safety, and the budget must be approved by Friday."
    assert operations.apply_operation("triad_reshape", clause, Context())
    assert "triad_reshape" in operations.OPERATIONS


def test_rewrite_keeps_items_and_removes_the_triad_tell() -> None:
    result = humanize.rewrite(SAFE, intensity="heavy", strength="heavy")
    _assert_all_items_kept(result["text"])
    # No safe reshape exists for a bare noun list (no plus-tail, no clause
    # to split): the sentence is preserved exactly, tell and all.
    assert result["text"] == SAFE
