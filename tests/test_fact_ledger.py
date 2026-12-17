"""Fact ledger extraction and comparison (Phase 1, mocked/local only)."""
from __future__ import annotations

from backend.core import ai, fact_ledger
from backend.core.fact_ledger import build_fact_ledger, compare_fact_ledgers


def _codes(source: str, candidate: str) -> dict[str, str]:
    """code -> severity for the issues of candidate against source."""
    issues = fact_ledger.validate(source, candidate)
    return {issue.code: issue.severity for issue in issues}


def _hard(source: str, candidate: str) -> set[str]:
    return {
        issue.code
        for issue in fact_ledger.validate(source, candidate)
        if issue.severity == "hard"
    }


def test_build_extracts_facts_conservatively() -> None:
    text = (
        "On 13 December, Dr. Ada Lovelace paid $5 for 20 minutes at 8:30, "
        "a 12.5% rise. She must not resign before Friday [2]. "
        "See https://example.com/a and `code_x`. \"Keep this\" stayed."
    )
    ledger = build_fact_ledger(text)
    assert ledger.dates == ["december 13"]
    assert ledger.times == ["8:30"]
    assert ledger.percentages == ["12.5%"]
    assert ledger.currencies == ["$5"]
    assert ledger.units == ["20 min"]
    assert "https://example.com/a" in ledger.urls
    assert "ada" in ledger.names and "lovelace" in ledger.names
    assert "december" in ledger.names
    kinds = {span.kind for span in ledger.protected_spans}
    assert {"quote", "code", "citation", "url"} <= kinds
    assert ledger.negations["not"] == 1
    assert ledger.modals["must"] == 1
    assert ledger.temporal_markers == ["before"]
    assert {fact.word for fact in ledger.action_facts} == {"resign"}


def test_relation_extraction_is_high_confidence_only() -> None:
    ledger = build_fact_ledger("Ada approved the budget for March.")
    assert len(ledger.relations) == 1
    rel = ledger.relations[0]
    assert rel.subject == "ada"
    assert rel.action == "approved"
    assert rel.object == "budget"
    assert rel.confidence == "high"


def test_number_percentage_currency_and_unit_changes_are_hard() -> None:
    source = "Loans fell by 18% to $42 over 20 minutes in 2024."
    assert "missing_percentage" in _hard(source, "Loans fell to $42 over 20 minutes in 2024.")
    assert "changed_number" in _hard(source, "Loans fell by 9% to $42 over 20 minutes in 2024.")
    assert "missing_number" in _hard(source, "Loans fell by 18% to $42 over 20 minutes.")
    assert "missing_unit" in _hard(source, "Loans fell by 18% to $42 in 2024.")


def test_date_and_time_changes_are_hard() -> None:
    source = "The visit on 13 December at 8:30 was moved."
    assert "changed_date" in _hard(source, "The visit on 14 December at 8:30 was moved.")
    assert "changed_date" in _hard(source, "The visit on 13 December at 9:30 was moved.")


def test_name_url_quote_and_code_changes_are_hard() -> None:
    source = 'We thanked Ada, sent https://example.com/a, wrote "keep this" and ran `x = 1`.'
    assert "missing_name" in _hard(source, 'We thanked her, sent https://example.com/a, wrote "keep this" and ran `x = 1`.')
    assert "changed_url" in _hard(source, 'Ada sent https://example.com/b, wrote "keep this" and ran `x = 1`.')
    assert "changed_quote" in _hard(source, 'Ada sent https://example.com/a, wrote "drop this" and ran `x = 1`.')
    assert "changed_code" in _hard(source, 'Ada sent https://example.com/a, wrote "keep this" and ran `x = 2`.')


def test_possessive_name_is_not_missing() -> None:
    # Curly apostrophes split the source token; the cleaned output keeps the
    # possessive. The same name is still present.
    source = "Reuben’s little girl came early."
    candidate = "Reuben's little girl came early."
    assert "missing_name" not in _hard(source, candidate)


def test_negation_quantifier_modal_comparison_is_symmetric() -> None:
    source = "She must not approve all three plans."
    assert "missing_negation" in _hard(source, "She must approve all three plans.")
    assert "changed_negation" in _hard(source, "She must not not approve all three plans.")
    assert "missing_quantifier" in _hard(source, "She must not approve three plans.")
    assert "changed_quantifier" in _hard(
        "She must approve three plans.", "She must only approve three plans."
    )
    assert "missing_modal" in _hard(source, "She not approve all three plans.")
    assert "changed_modal" in _hard(
        "She may approve the plan today.", "She must approve the plan today."
    )


def test_soft_modal_change_is_a_warning_not_a_rejection() -> None:
    # can -> may crosses modal groups (ability -> possibility): soft warning.
    source = "She can approve the plan today."
    candidate = "She may approve the plan today."
    codes = _codes(source, candidate)
    assert codes.get("changed_modal") == "soft"
    assert ai.validate_candidate(source, candidate)
    # can -> could stays inside one group: no modal issue at all.
    assert "changed_modal" not in _codes(source, "She could approve the plan today.")


def test_action_missing_is_hard_but_synonym_wording_is_not() -> None:
    source = "Mr. Kaysar Hamid resigned on 13 December."
    assert "missing_action" in _hard(source, "Mr. Kaysar Hamid left on 13 December.")
    assert "missing_action" not in _hard(
        source, "On 13 December, Mr. Kaysar Hamid resigned from the role."
    )


def test_event_order_and_role_swap_are_soft_warnings() -> None:
    source = "Ada approved the budget on 10 December, then she signed it on 13 December."
    reordered = "Ada approved the budget on 13 December, then she signed it on 10 December."
    codes = _codes(source, reordered)
    assert codes.get("possible_event_order_change") == "soft"
    assert "changed_date" not in _hard(source, reordered)

    swapped = "The budget was approved by Ada on 10 December."
    codes = _codes("Ada approved the budget on 10 December.", swapped)
    assert codes.get("possible_subject_object_change") == "soft"


def test_clean_paraphrase_has_no_hard_issues() -> None:
    source = (
        "People know cows as domesticated, four-legged animals. Each has two "
        "horns, a pair of ears, large eyes and a tail ending in a tuft of hair."
    )
    candidate = (
        "Cows are domesticated animals that stand on four legs. They bear two "
        "horns, a pair of ears, large eyes, and a tail tipped with a tuft of hair."
    )
    assert _hard(source, candidate) == set()
    assert ai.validate_candidate(source, candidate)


def test_validate_candidate_still_rejects_changed_number() -> None:
    assert not ai.validate_candidate(
        "Library loans fell by 18% in one survey of first-year students in 2024.",
        "Library loans fell by 44% in one survey of first-year students in 2024.",
    )


def test_compare_fact_ledgers_directly() -> None:
    src = build_fact_ledger("The tax was $42 in 2024.")
    cand = build_fact_ledger("The tax was $43 in 2024.")
    issues = compare_fact_ledgers(src, cand)
    assert any(i.code == "changed_number" and i.severity == "hard" for i in issues)
    assert all(i.kind == i.code for i in issues)  # compat alias
