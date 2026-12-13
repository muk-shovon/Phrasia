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


def test_humanizer_main_screen_is_input_humanize_output_copy() -> None:
    source = (ROOT / "pages" / "humanize.ts").read_text(encoding="utf-8")
    # Tone/strength controls stay in the code but are hidden off the main screen.
    assert 'controls.classList.add("hidden")' in source
    assert 'controls.setAttribute("aria-hidden", "true")' in source
    # The visible action row is only Humanize plus Copy.
    assert "row.append(humanizeBtn, copyBtn);" in source
    # Requests always send the current default tone with medium strength.
    assert 'const DEFAULT_TONE = "casual";' in source
    assert 'const DEFAULT_INTENSITY = "medium";' in source
    assert "tone: DEFAULT_TONE," in source
    assert "strength: strengthFor(DEFAULT_INTENSITY)," in source
    assert "intensity: DEFAULT_INTENSITY," in source
    assert "tone: toneSel.value" not in source
    assert "strength: strengthFor(intensitySel.value)" not in source
    assert "intensity: intensitySel.value" not in source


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
