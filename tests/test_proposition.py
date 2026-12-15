"""Proposition-first conservative rewriting.

The proposition (actor, action, receiver, order, time, quantity, polarity,
certainty, cause/contrast/condition) must survive every rewrite. Small
edits are allowed when they remove a strong pattern tell; there is no
forced minimum edit distance and no synonym-swapping strategy.
"""
from __future__ import annotations

from backend.core import ai, fact_ledger

_NATURAL = [
    "The nurse starts at 8:30 and the handover takes 20 minutes for 12 nurses in March.",
    "Library loans fell by 18% in one survey of first-year students in 2024.",
    "The rota stayed the same all week despite the extra shifts in the ward.",
    "Our office moved to the fourth floor in April and the old room is now a meeting space.",
    "The committee approved the budget after a long discussion on Monday afternoon.",
    "She signed the letter and sent a copy to the regional office on Friday.",
    "The train arrived late because of heavy rain near the river crossing north.",
    "Students returned the books before the library closed early that evening.",
]
_TELL = (
    "Furthermore, a shared document can serve as a single source of truth "
    "for the whole team, ensuring that everyone has access to the latest updates."
)
_TELL_FIXED = (
    "A shared document can also give the whole team one reliable place "
    "to look for the latest updates."
)


def test_guide_and_prompts_require_preserving_the_proposition() -> None:
    guide = " ".join(ai.guide().split())
    assert "Preserve the proposition" in guide
    assert "who or what" in guide
    assert "cause, contrast or condition" in guide
    assert "minimum wording" in guide
    assert "safest natural restructuring" in guide
    compact = " ".join(ai.COMPACT_RULES.split())
    assert "Preserve the proposition" in compact
    doc = " ".join(ai._DOC_INSTRUCTIONS.split())
    assert "Preserve each proposition" in doc


def test_small_edit_that_removes_a_strong_tell_is_accepted() -> None:
    source = " ".join(_NATURAL + [_TELL])
    candidate = " ".join(_NATURAL + [_TELL_FIXED])
    # Well under any flat minimum-change threshold, yet a real fix.
    assert ai._change_ratio(source, candidate) < 0.10
    assert ai.validate_candidate(source, candidate)


def test_tiny_synonym_only_edit_is_still_rejected() -> None:
    source = " ".join(_NATURAL + [_TELL])
    candidate = source.replace("stayed the same", "remained unchanged")
    assert ai._change_ratio(source, candidate) < 0.10
    assert not ai.validate_candidate(source, candidate)


def _codes(source: str, candidate: str) -> dict[str, str]:
    return {issue.code: issue.severity for issue in fact_ledger.validate(source, candidate)}


def test_dropped_cause_relation_is_a_soft_proposition_warning() -> None:
    codes = _codes(
        "She left because the train was late.",
        "She left. The train was late.",
    )
    assert codes.get("possible_proposition_change") == "soft"


def test_equivalent_cause_marker_is_not_a_proposition_change() -> None:
    codes = _codes(
        "She left because the train was late.",
        "She left since the train was late.",
    )
    assert "possible_proposition_change" not in codes


def test_added_condition_relation_is_a_soft_proposition_warning() -> None:
    codes = _codes(
        "The train was late.",
        "If the train was late, she left.",
    )
    assert codes.get("possible_proposition_change") == "soft"
