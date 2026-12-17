"""Positioning guardrails: one tagline everywhere, no forbidden claims.

Surfaces scanned are the user-facing copy: README/SUMMARY/DECISIONS, the
current docs, eval README, and the frontend source. Historical/internal
notes and third-party project names are out of scope.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"

TAGLINE = "Natural, meaning-safe rewriting with an honest style signal."

FORBIDDEN = (
    "undetectable",
    "bypass",
    "100% human",
    "0% ai",
    "detector-proof",
    "guaranteed human",
)

UNVERIFIED_SPEED_CLAIMS = (
    "lightning-fast",
    "blazing fast",
    "instant results",
    "99% accurate",
    "always accurate",
    "perfect grammar",
    "guaranteed accuracy",
)


def _surface_paths() -> list[Path]:
    paths = [
        ROOT / "README.md",
        ROOT / "SUMMARY.md",
        ROOT / "DECISIONS.md",
        ROOT / "eval" / "README.md",
        FRONTEND / "index.html",
    ]
    paths += [
        ROOT / "docs" / name
        for name in (
            "HONESTY.md", "ARCHITECTURE.md", "API_REFERENCE.md",
            "SAAS_OPERATIONS.md", "LEVELS.md", "DETECTOR_MODEL_CARD.md",
            "DETECTOR_DATA.md",
        )
    ]
    paths += sorted((FRONTEND / "src").rglob("*.ts"))
    return paths


def _blob() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in _surface_paths()
        if path.is_file()
    ).lower()


def test_tagline_present_on_key_surfaces() -> None:
    for relative in ("README.md", "SUMMARY.md", "DECISIONS.md"):
        assert TAGLINE in (ROOT / relative).read_text(encoding="utf-8"), relative
    main_ts = (FRONTEND / "src" / "main.ts").read_text(encoding="utf-8")
    index_html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    humanize_ts = (FRONTEND / "src" / "pages" / "humanize.ts").read_text(encoding="utf-8")
    assert TAGLINE in main_ts
    assert TAGLINE in index_html
    assert TAGLINE in humanize_ts


def test_no_forbidden_detector_claims_in_user_facing_copy() -> None:
    blob = _blob()
    for phrase in FORBIDDEN:
        assert phrase not in blob, phrase


def test_no_unverified_speed_or_accuracy_superlatives() -> None:
    blob = _blob()
    for phrase in UNVERIFIED_SPEED_CLAIMS:
        assert phrase not in blob, phrase
