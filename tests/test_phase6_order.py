"""Phase 6: conservative entity/date/role/temporal order checks.

The fixtures in ``tests/fixtures/phase6_order_cases.json`` pair a source and a
candidate. Order and role checks start as warnings; only a high-confidence
date-to-action move or an active proper-name role swap is hard.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.core import ai, fact_ledger, humanizer

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "phase6_order_cases.json").read_text(encoding="utf-8")
)


def _codes(source: str, candidate: str) -> dict[str, str]:
    return {issue.code: issue.severity for issue in fact_ledger.validate(source, candidate)}


def _hard(source: str, candidate: str) -> set[str]:
    return {
        issue.code
        for issue in fact_ledger.validate(source, candidate)
        if issue.severity == "hard"
    }


def test_fixtures_are_complete() -> None:
    assert {
        "role_swap", "swapped_dates", "changed_temporal_order", "changed_before_after",
        "added_claim", "synonym_paraphrase", "passive_paraphrase", "merged_paragraph",
        "split_paragraph", "action_object_pair", "entity_order",
    } <= set(FIXTURES)


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_fixture_expectations(name: str) -> None:
    case = FIXTURES[name]
    codes = _codes(case["source"], case["candidate"])
    for code in case.get("hard", []):
        assert codes.get(code) == "hard", (name, code, codes)
    for code in case.get("soft", []):
        assert codes.get(code) == "soft", (name, code, codes)
    for code in case.get("forbid_hard", []):
        assert codes.get(code) != "hard", (name, code, codes)
    for code in case.get("forbid_soft", []):
        assert codes.get(code) is None, (name, code, codes)


def test_active_proper_name_role_swap_is_rejected() -> None:
    case = FIXTURES["role_swap"]
    assert not ai.validate_candidate(case["source"], case["candidate"])
    hints = ai.failure_hints(case["source"], case["candidate"])
    assert any("role_swap" in hint for hint in hints)


def test_swapped_date_action_pairing_is_rejected() -> None:
    case = FIXTURES["swapped_dates"]
    assert not ai.validate_candidate(case["source"], case["candidate"])


def test_safe_clause_reorder_keeps_dates_with_their_actions() -> None:
    source = "On 13 December she signed it; she had approved the budget on 10 December."
    candidate = "She had approved the budget on 10 December; on 13 December she signed it."
    # The date order in the text changes, so a soft warning is expected, but
    # every date still belongs to the same action: no hard rejection.
    assert "date_event_order_changed" not in _hard(source, candidate)
    assert ai.validate_candidate(source, candidate)


def test_passive_and_merge_split_do_not_hard_reject() -> None:
    for name in ("passive_paraphrase", "merged_paragraph", "split_paragraph"):
        case = FIXTURES[name]
        assert _hard(case["source"], case["candidate"]) == set(), name


def test_humanize_report_exposes_soft_warnings_additively() -> None:
    result = humanizer.humanize(
        "Ada approved the budget on 10 December, then she signed it on 13 December.",
        tone="conversational",
        strength="standard",
    )
    assert result["sentences"]
    assert "warnings" in result["sentences"][0]
    assert "warnings" in result["alignment"][0]
    assert isinstance(result["alignment"][0]["warnings"], list)
    assert all("code" in warning and "detail" in warning for warning in result["alignment"][0]["warnings"])


def test_warnings_helper_returns_soft_issues_only() -> None:
    soft = fact_ledger.warnings("The team met on Monday.", "The team met on Monday and celebrated a record profit.")
    assert soft and all(issue.severity == "soft" for issue in soft)
    assert fact_ledger.soft_issues is fact_ledger.warnings
