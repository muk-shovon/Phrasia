"""Phase 7: local proofread workflow (report only, never silently edits)."""
from __future__ import annotations

from pathlib import Path

from backend.core import fact_ledger
from backend.core.proofread import proofread

FRONTEND = Path(__file__).resolve().parents[1] / "frontend" / "src"

REQUIRED_KEYS = {
    "meaning_preserved", "hard_violations", "warnings", "risky_sentences",
    "changed_numbers", "changed_names", "changed_quotes", "changed_urls",
    "changed_negations", "changed_quantifiers", "changed_modals",
    "possible_event_order_changes", "grammar_warnings", "layout_warnings",
    "style_tells", "corrected_text", "correction_available",
}


def _codes(entries: list[dict]) -> list[str]:
    return [entry["code"] for entry in entries]


def test_clean_paraphrase_preserves_meaning() -> None:
    result = proofread("The report was short and clear.", "The report was brief and plain.")
    assert REQUIRED_KEYS <= set(result)
    assert result["meaning_preserved"] is True
    assert result["hard_violations"] == []
    assert result["changed_numbers"] == []
    assert result["correction_available"] is False
    assert result["corrected_text"] is None


def test_changed_date_number_name_and_url_are_exact() -> None:
    source = "Ada paid $5 for the book on 10 December. See https://example.com/a for details."
    rewritten = "Ada paid $9 for the book on 13 December. See https://example.com/b for details."
    result = proofread(source, rewritten)
    assert result["meaning_preserved"] is False
    assert "changed_date" in _codes(result["hard_violations"])
    assert {entry["value"] for entry in result["changed_numbers"]} >= {
        "$5", "$9", "december 10", "december 13",
    }
    assert {entry["value"] for entry in result["changed_urls"]} == {
        "https://example.com/a", "https://example.com/b",
    }
    details = " ".join(entry["detail"] for entry in result["changed_numbers"])
    assert "december 10" in details and "december 13" in details


def test_missing_name_negation_modal_and_quantifier_changes() -> None:
    source = "The award went to Ada. She must not resign, and all staff stayed."
    rewritten = "The award went to Bob. She may resign, and some staff stayed."
    result = proofread(source, rewritten)
    assert result["meaning_preserved"] is False
    assert {entry["value"] for entry in result["changed_names"]} == {"ada", "bob"}
    assert {entry["value"] for entry in result["changed_negations"]} == {"not"}
    assert {entry["value"] for entry in result["changed_modals"]} == {"must", "may"}
    assert {entry["value"] for entry in result["changed_quantifiers"]} == {"all", "some"}
    assert result["risky_sentences"]


def test_sentence_initial_name_swap_is_listed() -> None:
    result = proofread("Ada approved the budget.", "Bob approved the budget.")
    assert {entry["value"] for entry in result["changed_names"]} == {"ada", "bob"}


def test_changed_quote_is_reported() -> None:
    result = proofread(
        'She said "keep this" to the team.',
        'She said "drop this" to the team.',
    )
    assert result["meaning_preserved"] is False
    assert result["changed_quotes"]
    assert "changed_quote" in _codes(result["hard_violations"])


def test_swapped_date_actions_are_possible_event_order_changes() -> None:
    result = proofread(
        "Ada approved the budget on 10 December, then she signed it on 13 December.",
        "Ada approved the budget on 13 December, then she signed it on 10 December.",
    )
    assert result["meaning_preserved"] is False
    assert "date_event_order_changed" in _codes(result["possible_event_order_changes"])
    assert "date_event_order_changed" in _codes(result["hard_violations"])


def test_grammar_warnings_and_safe_correction() -> None:
    rewritten = "she went to a office to see the the report"
    result = proofread("She went to an office to see the report.", rewritten)
    codes = _codes(result["grammar_warnings"])
    assert {"repeated_word", "a_an_agreement", "missing_terminal_punctuation"} <= set(codes)
    assert result["correction_available"] is True
    assert result["corrected_text"] == "She went to an office to see the report."
    # The suggestion itself must not introduce a hard fact problem.
    assert fact_ledger.hard_issues(
        "She went to an office to see the report.", result["corrected_text"]
    ) == []
    assert result["risky_sentences"][0]["index"] == 1


def test_unbalanced_quotes_are_warned_but_not_guessed() -> None:
    result = proofread("She kept the note.", 'She kept the "note.')
    assert "unbalanced_quotes" in _codes(result["grammar_warnings"])
    assert result["correction_available"] is False
    assert result["corrected_text"] is None


def test_correction_never_touches_quotes_or_code() -> None:
    rewritten = 'She said "the the report" was ready and saw a office in `a the file`.'
    result = proofread('She said "the the report" was ready.', rewritten)
    assert result["corrected_text"] is not None
    assert '"the the report"' in result["corrected_text"]
    assert "`a the file`" in result["corrected_text"]
    assert "an office" in result["corrected_text"]


def test_layout_and_style_tells_are_reported() -> None:
    result = proofread(
        "The team delivered the report.\n\nThe team reviewed it carefully.",
        "Furthermore, the team delivered the report. Moreover, the team reviewed it carefully.",
    )
    assert any(
        entry["code"] == "paragraph_count_changed" for entry in result["layout_warnings"]
    )
    assert {tell["id"] for tell in result["style_tells"]} >= {"stock-opener"}


def test_proofread_endpoint_returns_the_structured_report(client) -> None:
    response = client.post(
        "/api/proofread",
        json={
            "original": "Ada approved the budget on 10 December.",
            "rewritten": "Ada approved the budget on 13 December.",
            "purpose": "general",
            "tone": "neutral",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert REQUIRED_KEYS <= set(body)
    assert body["meaning_preserved"] is False
    assert body["changed_numbers"]
    assert body["grammar_warnings"] == []


def test_proofread_endpoint_rejects_empty_rewrite(client) -> None:
    response = client.post(
        "/api/proofread", json={"original": "Hello world.", "rewritten": ""}
    )
    assert response.status_code == 422


def test_frontend_has_no_proofread_action() -> None:
    # Constraint: no Proofread button/card/status anywhere on the Humanize
    # page, and no frontend client/types for it. The backend endpoint stays
    # as an internal capability (tested above) but is not wired into the UI.
    for relative in ("pages/humanize.ts", "api.ts", "types.ts"):
        source = (FRONTEND / relative).read_text(encoding="utf-8")
        assert "proofread" not in source.lower(), relative
    page = (FRONTEND / "pages" / "humanize.ts").read_text(encoding="utf-8")
    assert "row.append(humanizeBtn, copyBtn, regenerateBtn);" in page
