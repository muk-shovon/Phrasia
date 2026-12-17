"""Phase 8: every Humanizer control is visible, honest, and wired."""
from __future__ import annotations

from pathlib import Path

from backend.core import humanizer

ROOT = Path(__file__).resolve().parents[1] / "frontend" / "src"


def _page() -> str:
    return (ROOT / "pages" / "humanize.ts").read_text(encoding="utf-8")


def test_action_row_is_humanize_copy_regenerate_only() -> None:
    page = _page()
    assert "row.append(humanizeBtn, copyBtn, regenerateBtn);" in page
    # Other row actions are not mounted in the simple UI.
    assert "row.append(proofreadBtn)" not in page
    assert "row.append(txtBtn" not in page
    assert '"Humanize"' in page and '"Copy"' in page and '"Regenerate"' in page
    # Copy copies the current output, not the original input.
    assert "navigator.clipboard.writeText(plainOutput)" in page


def test_extra_cards_are_not_mounted_in_simple_ui() -> None:
    page = _page()
    assert "root.append(feedbackCard, styleCard, sentenceCard)" not in page
    assert "root.append(proofreadCard)" not in page
    # Renderers still exist for the (detached) hosts; the page itself stays
    # to controls + Original/Rewritten + Humanize/Copy.
    assert "function renderStyle" in page
    assert "function renderSentences" in page


def test_honest_provider_strings() -> None:
    page = _page()
    for text in (
        "Rewritten with Groq and checked locally",
        "Groq candidate accepted after fact and grammar checks",
        "Local fallback used because the Groq candidate failed validation",
        "Local pattern signal - not a commercial detector score",
        "This text was sent to Groq for rewriting and checked locally before acceptance.",
        "Rewritten with the in-process Python-trained ML model and checked locally",
        "Local ML candidate accepted after fact and grammar checks",
        "Local ML rewrite uses an in-process trained model from 15 books to propose rewrites and select the best candidate, fact-safe.",
        "No Groq API key is set and the local ML model is not trained. The local deterministic engine was used.",
        "The local ML model is not trained or installed. The local deterministic engine was used.",
        "Model used:",
        "Fallback:",
        "Meaning-safety:",
        "Words changed:",
    ):
        assert text in page, text
    # No legacy external-endpoint wording remains in the Humanizer page.
    for stale in ("Offline ML", "Ollama", "LM Studio", "model endpoint"):
        assert stale not in page, stale
    # The old always-local claims are gone from the Humanizer page.
    assert "No external API, network or model" not in page
    assert "Local rule engine. No external" not in page


def test_humanize_meta_mode_typing_is_not_a_literal() -> None:
    types = (ROOT / "types.ts").read_text(encoding="utf-8")
    assert 'mode: "offline";' not in types
    assert "mode: string;" in types
    assert "interface ValidationSummary" in types
    assert "validation?: ValidationSummary" in types


def test_main_footer_no_longer_claims_local_only() -> None:
    main = (ROOT / "main.ts").read_text(encoding="utf-8")
    assert "No external API, network or model" not in main
    assert "Groq when configured" in main


def test_sentences_use_stable_identity_for_refresh() -> None:
    page = _page()
    assert "function sentenceSpan" in page
    assert "function replaceSentenceText" in page
    assert "replaceSentenceText(index, result.text)" in page
    assert "replaceSentenceText(index, alt.text)" in page


def test_humanizer_meta_carries_additive_validation_summary() -> None:
    result = humanizer.humanize(
        "Ada approved the budget on 10 December.",
        tone="conversational",
        strength="standard",
    )
    validation = result["meta"]["validation"]
    assert validation["meaning_preserved"] is True
    assert validation["hard_violations"] == []
    assert validation["hard_issue_codes"] == []
    assert isinstance(validation["warning_count"], int)
    assert validation["sentences_reviewed"] >= 1
    # Old top-level/internal fields are untouched by the additive summary.
    assert set(result) >= {"text", "sentences", "alignment", "summary", "report", "audit", "meta"}
    rule_result = humanizer.humanize(
        "Ada approved the budget on 10 December.",
        tone="conversational",
        strength="standard",
        engine_mode="rule",
    )
    assert rule_result["meta"]["ai_mode"] == "rule"
