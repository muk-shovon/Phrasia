"""Changed-coverage hard gate: no eligible sentence may return unchanged."""
from __future__ import annotations

from backend.core import ai, quality

SOURCE = (
    "The library opens on Sundays. "
    "Students return their books before the desk closes at six. "
    "The reading room stays quiet after lunch."
)
FULL = (
    "On Sundays, the library opens. "
    "Before the desk closes at six, students return their books. "
    "After lunch, the reading room stays quiet."
)
PARTIAL = (
    "On Sundays, the library opens. "
    "Students return their books before the desk closes at six. "
    "The reading room stays quiet after lunch."
)


def test_alignment_tracks_each_source_sentence() -> None:
    rows = ai._sentence_alignment(SOURCE, PARTIAL)
    assert [row["changed"] for row in rows] == [True, False, False]
    rows_full = ai._sentence_alignment(SOURCE, FULL)
    assert all(row["changed"] for row in rows_full)


def test_partial_coverage_rejected_then_regenerated() -> None:
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        return f"<p>{PARTIAL if len(calls) == 1 else FULL}</p>"

    out, done, fb, _reasons = ai.rewrite_document(
        SOURCE, chat_fn=chat, fallback=lambda paragraph: paragraph
    )
    assert len(calls) == 2
    assert "kept word for word" in calls[1]
    assert out == FULL
    assert done == 1 and fb == []
    assert ai._coverage_unchanged(SOURCE, out) == []


def test_cosmetic_only_candidate_is_rejected_by_final_audit() -> None:
    source = "The library opens on Sundays. Students return their books before the desk closes."
    cosmetic = "Also, the library opens on Sundays. Students return their books before the desk closes."
    assert quality.cosmetic_only(source, cosmetic)
    hint = ai._final_audit_hint(source, cosmetic)
    assert hint is not None and "cosmetic" in hint


def test_split_only_milk_sentence_is_cosmetic() -> None:
    source = "It gives us milk, which is a nourishing food."
    split = "It gives us milk. It is a nourishing food."
    assert quality.cosmetic_only(source, split)


def test_protected_only_paragraph_may_stay_identical() -> None:
    source = "Use `$A$1`."
    assert ai._strict_accept(source, source) is not None
