"""Phase 9: docs and settings wording match the actual Groq/local behavior."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend" / "src"

POSITIONING = "Natural, meaning-safe rewriting with an honest style signal."

REQUIRED_STATEMENTS = (
    POSITIONING,
    "Groq performs creative rewriting when configured.",
    "Phrasia protects facts and validates output locally.",
    "The local deterministic engine is the fallback.",
    "Text is sent to Groq only when Groq mode is enabled/configured.",
    "Local mode keeps processing on the user's machine.",
    "The local pattern score is not a commercial AI-detector score.",
    "No system can guarantee that every detector will classify text as human.",
    "Some sentences intentionally remain unchanged when rewriting risks meaning.",
    "Numbers, names, URLs, quotes, code and protected facts are preserved whenever possible.",
    "API keys are not shown in logs or responses.",
    "Free Groq limits may trigger repair or fallback.",
    "Phrasia is free for everyone, with no word quota.",
    "Auto / Groq API / Offline ML",
    "Offline ML:",
)

STALE_PHRASES = (
    "provider-free",
    "No external API, no API key, no outbound network call at runtime",
    "Target AI-signal score",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_readme_documents_the_reconciled_positioning() -> None:
    readme = _read("README.md")
    for statement in REQUIRED_STATEMENTS:
        assert statement in readme, statement
    for stale in STALE_PHRASES:
        assert stale not in readme, stale


def test_summary_and_decisions_match_the_readme() -> None:
    for relative in ("SUMMARY.md", "DECISIONS.md"):
        text = _read(relative)
        assert POSITIONING in text, relative
        assert "Groq" in text and "local" in text.lower(), relative
        for stale in STALE_PHRASES:
            assert stale not in text, (relative, stale)


def test_changelog_records_the_groq_and_settings_changes() -> None:
    changelog = _read("CHANGELOG.md")
    assert POSITIONING in changelog
    assert "target_score" in changelog
    assert "diagnostic ratio" in changelog
    # The superseded provider-free history is labelled as such.
    assert "superseded" in changelog


def test_notes_current_direction_is_authoritative() -> None:
    notes = _read("docs/NOTES.md")
    direction = notes.split("## Phrasia current direction", 1)[1]
    assert POSITIONING in direction
    assert "target_score" in direction
    assert "not a commercial AI-detector score" in direction


def test_settings_ui_no_longer_presents_a_target_score() -> None:
    settings_page = (FRONTEND / "pages" / "settings.ts").read_text(encoding="utf-8")
    assert "Target AI-signal score" not in settings_page
    assert '"Target AI-signal score"' not in settings_page
    assert "Writing quality target" not in settings_page  # removed, not renamed
    humanize_page = (FRONTEND / "pages" / "humanize.ts").read_text(encoding="utf-8")
    assert "Local proxy score" not in humanize_page
    assert "Local pattern signal (not a commercial detector score)" in humanize_page


def test_old_settings_files_with_target_score_still_load(tmp_path, monkeypatch) -> None:
    from backend.api import routes_settings

    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"target_score": 42.5, "mode": "ninja", "tone": "professional"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(routes_settings, "SETTINGS_PATH", path)
    loaded = routes_settings.load_settings()
    assert loaded["target_score"] == 42.5
    assert loaded["mode"] == "ninja"
    assert loaded["tone"] == "professional"
    # Saving other settings preserves the legacy key on disk.
    routes_settings.save_settings({"tone": "formal"})
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["target_score"] == 42.5
    assert stored["tone"] == "formal"


def test_no_user_facing_detector_guarantee_claims() -> None:
    blob = "\n".join(
        _read(relative)
        for relative in ("README.md", "SUMMARY.md", "DECISIONS.md", "CHANGELOG.md")
    )
    for claim in ("undetectable", "100% human", "guaranteed human", "bypass"):
        assert claim not in blob.lower(), claim
    frontend_blob = "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in FRONTEND.rglob("*.ts")
    )
    for claim in ("undetectable", "bypass"):
        assert claim not in frontend_blob.lower(), claim
