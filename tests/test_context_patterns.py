"""Context modes + categorized naturalness patterns (no voice features)."""
from __future__ import annotations

from pathlib import Path

from backend.core import ai

ROOT = Path(__file__).resolve().parents[1]


def test_guide_covers_pattern_categories() -> None:
    guide = " ".join(ai.guide().split())
    for phrase in (
        "Significance inflation",
        "unsupported specificity",
        "superficial -ing",
        "AI vocabulary",
        "Copula avoidance",
        "stacked qualifiers",
        "Fake contrast",
        "synonym cycling",
        "false ranges",
        "forced triads",
        "Chat and reader-directed filler",
        "Mechanical shapes",
        "manufactured punchline fragments",
        "Dash overload",
    ):
        assert phrase.lower() in guide.lower(), phrase


def test_guide_states_the_exceptions() -> None:
    guide = " ".join(ai.guide().split())
    assert "carries real meaning" in guide
    assert "deliberate repetition" in guide
    assert "technical terms" in guide
    assert "do not rewrite code comments into prose" in guide
    assert "slangy" in guide


def test_context_modes_are_accepted_purposes() -> None:
    from backend.api.schemas import HumanizeRequest

    for purpose in ("readme", "design_doc", "code_comment", "slack"):
        assert HumanizeRequest(text="hello world this is text", purpose=purpose).purpose == purpose
    assert HumanizeRequest(text="hello world this is text", purpose="voice").purpose == "general"


def test_context_guidance_reaches_the_prompt() -> None:
    readme = ai.system_prompt(purpose="readme", tone="direct")
    assert "README: direct and scannable" in readme
    assert "install/usage steps exactly" in readme
    comment = ai.system_prompt(purpose="code_comment", tone="direct")
    assert "explain why, not the obvious what" in comment
    assert "never invent implementation behavior" in comment
    slack = ai.system_prompt(purpose="slack", tone="conversational")
    assert "corporate prose" in slack
    design = ai.system_prompt(purpose="design_doc", tone="formal")
    assert "system relationships" in design
    assert "changes responsibility" in design


def test_context_modes_map_to_local_tones_without_voice_features() -> None:
    assert ai.local_tone_for("slack", "neutral") == "casual"
    assert ai.local_tone_for("code_comment", "conversational") == "professional"
    assert ai.local_tone_for("readme", "neutral") == "professional"
    assert ai.local_tone_for("design_doc", "neutral") == "professional"


def test_frontend_offers_the_context_modes_in_the_humanizer() -> None:
    humanize = (ROOT / "frontend" / "src" / "pages" / "humanize.ts").read_text(encoding="utf-8")
    for value in ('"readme"', '"design_doc"', '"code_comment"', '"slack"'):
        assert value in humanize, value
    assert '"README"' in humanize
    assert '"Slack/message"' in humanize
    # Rewriting options live in the Humanizer, not Settings.
    settings = (ROOT / "frontend" / "src" / "pages" / "settings.ts").read_text(encoding="utf-8")
    for symbol in ("MODE_OPTIONS", "TONE_OPTIONS", "PURPOSE_OPTIONS", "ENGINE_OPTIONS", "engineSel", "locked_keywords"):
        assert symbol not in settings, symbol
