"""No frontend leftovers from removed features."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "frontend" / "src"
_STALE = ["api.meta", "api.diff", "progressFill", "retryJob", "cancelJob"]


def test_removed_feature_symbols_are_absent() -> None:
    blob = "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in ROOT.rglob("*.ts")
    )
    for symbol in _STALE:
        assert symbol not in blob


def test_no_inner_html_in_humanizer() -> None:
    source = (ROOT / "pages" / "humanize.ts").read_text(encoding="utf-8")
    assert "innerHTML" not in source
    assert re.search(r"h-56 md:h-64", source)


def test_humanizer_exposes_skill_report_and_options() -> None:
    source = (ROOT / "pages" / "humanize.ts").read_text(encoding="utf-8")
    for label in (
        "Tells found", "Needs review", "Replace dashes", "Straight quotes", "More options",
    ):
        assert label in source


def test_humanizer_sentence_card_uses_stable_identity_and_alternatives() -> None:
    source = (ROOT / "pages" / "humanize.ts").read_text(encoding="utf-8")
    # Sentence edits must locate the sentence by ordered position, not by the
    # first occurrence of its text.
    assert "function sentenceSpan" in source
    assert "function replaceSentenceText" in source
    assert "plainOutput.replace(currentText" not in source
    assert "plainOutput.replace(target" not in source
    assert "api.alternatives(" in source
    assert "Other options" in source
    for intent in ("conservative", "natural", "concise"):
        assert f'"value": "{intent}"' in source or f'value: "{intent}"' in source


def test_settings_shows_a_masked_key_when_one_is_saved() -> None:
    source = (ROOT / "pages" / "settings.ts").read_text(encoding="utf-8")
    assert '"****"' in source or "'****'" in source
    assert "No API key provided" in source
    # The mask must never be saved as if it were the key.
    assert "typedKey !== MASKED_KEY" in source


def test_settings_keeps_only_api_key_and_local_data_controls() -> None:
    source = (ROOT / "pages" / "settings.ts").read_text(encoding="utf-8")
    # API key add/remove stays in Settings; rewriting controls do not.
    assert "Save API key" in source
    assert "Remove Groq key" in source
    assert "Clear history" in source and "Clear cache" in source
    for removed in (
        "Mode", "Tone / register", "Purpose", "Variation", "Seed number", "Max rounds",
        "Keep some sentences nearly unchanged", "Locked keywords", "Engine",
        "Offline ML", "Ollama", "LM Studio",
    ):
        assert removed not in source, removed


def test_humanizer_main_screen_is_input_humanize_output_copy() -> None:
    source = (ROOT / "pages" / "humanize.ts").read_text(encoding="utf-8")
    # Purpose/tone/strength controls are visible, not hidden with aria-hidden.
    assert 'controls.classList.add("hidden")' not in source
    assert 'controls.setAttribute("aria-hidden", "true")' not in source
    assert 'fieldWrap("Purpose", purposeSel)' in source
    # The visible action row is Humanize, Copy, and Regenerate only.
    assert "row.append(humanizeBtn, copyBtn, regenerateBtn);" in source
    # Requests send the selected values, initialised from Settings. Phase 3:
    # the edit level replaces the old strength selector; strength is derived
    # from the level for the legacy backend field.
    assert "tone: toneSel.value," in source
    assert "strength: strengthForLevel(currentLevel())," in source
    assert "level: currentLevel()," in source
    assert "intensitySel" not in source
    assert "purpose: purposeSel.value," in source
    assert "initialRegister = registerForTone(settings.tone);" in source
    assert "initialPurpose = purposeFor(settings.purpose);" in source
    # The old hardcoded defaults are gone.
    assert 'const DEFAULT_TONE = "casual";' not in source
    assert 'const DEFAULT_INTENSITY = "medium";' not in source


def test_ui_discloses_groq_sends_text() -> None:
    humanize_page = (ROOT / "pages" / "humanize.ts").read_text(encoding="utf-8")
    settings_page = (ROOT / "pages" / "settings.ts").read_text(encoding="utf-8")
    ui = (ROOT / "ui.ts").read_text(encoding="utf-8")
    assert "sends your text to Groq" in humanize_page
    assert "GROQ_API_KEY" in settings_page
    assert "Ollama model" not in settings_page
    assert "Groq working" in ui and "bg-green-600" in ui
    assert "Groq not working" in ui and "bg-red-600" in ui
    assert "groqStatusPill" in humanize_page and "groqStatusPill" in settings_page
    assert "mlStatusPill" in ui and "mlStatusPill" in humanize_page
    assert "Ollama" not in humanize_page and "LM Studio" not in humanize_page
    assert "offline_ml" not in ui and "offline_ml" not in humanize_page


def test_rewritten_pane_has_only_yellow_changed_highlights() -> None:
    source = (ROOT / "pages" / "humanize.ts").read_text(encoding="utf-8")
    # No unchanged badge or inline review tag/underline in the rewritten output.
    assert '"unchanged"' not in source
    assert "Nearly unchanged" not in source
    assert "review-span-" not in source
    assert "decoration-violet" not in source
    assert "text-indigo-600" not in source
    assert "leftGlobal" not in source and "rightGlobal" not in source
    # Changed text is plain-text only, wrapped in one yellow span per diff fragment.
    assert "bg-yellow-200" in source
    assert "appendText(parent, text);" in source
    assert "span.addEventListener(\"click\"" in source
    assert "span.dataset.original" in source
