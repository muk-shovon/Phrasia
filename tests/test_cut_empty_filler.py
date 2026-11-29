"""STEP 3: content-free filler is cut with its own guard and thresholds."""
from __future__ import annotations

import pytest

from backend.engine import humanize, operations
from backend.engine.operations import cut_empty_filler
from backend.engine.operations.base import Context


@pytest.mark.parametrize(
    ("span", "expected"),
    [
        ("2024 workers", "number"),
        ("Dana Lee", "name"),
        ("not clear", "hedge_or_negation"),
        ("may help", "hedge_or_negation"),
        ("all teams", "quantifier"),
        ("the implementation", "technical_term"),
        ("one, two, three", "list_items"),
        ('"draft"', "protected_token"),
    ],
)
def test_guard_reasons_refuse_fact_carrying_spans(span: str, expected: str) -> None:
    assert expected in cut_empty_filler.guard_reasons(span, Context())


def test_guard_refuses_locked_keyword() -> None:
    context = Context(locked_keywords=["confidential"])
    assert "locked_keyword" in cut_empty_filler.guard_reasons("confidential notes", context)


def test_whole_sentence_guard_refuses_unique_fact() -> None:
    reasons = cut_empty_filler.whole_sentence_reasons(
        "That is the real milestone.", Context()
    )
    assert any(
        reason.startswith("unique_fact:") or reason.startswith("fact_carrying_modifier:")
        for reason in reasons
    )


def test_restating_closer_is_cut_without_touching_earlier_facts() -> None:
    source = "The results cut latency. That is the real win."
    context = Context()
    candidate = cut_empty_filler.best(source, context)
    assert candidate is not None
    assert candidate.text == "The results cut latency."
    accepted = [item for item in context.cut_decisions if item["accepted"]]
    assert len(accepted) == 1
    assert accepted[0]["rule"] == "closer-stock"


def test_staged_opener_can_remove_a_whole_sentence() -> None:
    context = Context()
    candidate = cut_empty_filler.best("Let's dive in.", context)
    assert candidate is not None
    assert candidate.text == ""
    assert candidate.category == "whole_sentence"
    assert candidate.content_min == 0.95
    decision = context.cut_decisions[0]
    assert decision["accepted"] is True
    assert decision["reasons"] == []


def test_empty_intensifier_is_cut_with_its_own_threshold() -> None:
    context = Context()
    candidate = cut_empty_filler.best("The tool is very useful.", context)
    assert candidate is not None
    assert candidate.text == "The tool is useful."
    assert candidate.category == "filler_intensifier"
    assert candidate.content_min == 0.95
    assert candidate.dropped == ["very"]


def test_fact_bearing_fixture_has_no_unsafe_cut() -> None:
    source = "The beta plan may help all 2024 teams, but Dana needs no exceptions."
    context = Context()
    assert cut_empty_filler.best(source, context) is None
    assert all(not item["accepted"] for item in context.cut_decisions)
    result = humanize.rewrite(source, intensity="heavy", strength="heavy")
    for token in ("2024", "Dana", "may", "all", "no"):
        assert token in result["text"]


def test_each_deletion_category_has_its_own_content_threshold() -> None:
    thresholds = operations.cut_empty_filler.CONTENT_MIN
    assert thresholds == {
        "catalog_drop": 0.90,
        "initial_fluff": 0.90,
        "filler_intensifier": 0.95,
        "whole_sentence": 0.95,
    }
    assert len(set(thresholds.values())) > 1
    result = humanize.rewrite(
        "This is a very useful tool.", intensity="heavy", strength="heavy"
    )
    assert result["meta"]["cut_content_min"] == thresholds


def test_rejection_reasons_are_recorded_in_meta_and_report() -> None:
    result = humanize.rewrite(
        "The plan is clear. Should I continue?", intensity="heavy", strength="heavy"
    )
    rejected = [
        item for item in result["meta"]["cut_decisions"] if not item["accepted"]
    ]
    assert rejected
    assert any("hedge_or_negation" in item["reasons"] for item in rejected)
    assert result["report"]["cut_decisions"] == result["meta"]["cut_decisions"]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("This is a very useful tool.", "This is a useful tool."),
        ("Let's dive in. The plan is simple.", "The plan is simple."),
        ("The results cut latency. That is the real win.", "The results cut latency."),
    ],
)
def test_accepted_cut_changes_final_output(source: str, expected: str) -> None:
    result = humanize.rewrite(source, intensity="heavy", strength="heavy")
    assert result["text"] == expected
    assert result["text"] != source
