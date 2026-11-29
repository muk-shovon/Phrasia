"""Group 1: clause reorder."""
from __future__ import annotations

from backend.engine import humanize, meaning, validators
from backend.engine.operations import clause_reorder
from backend.engine.operations.clause_reorder import apply
from backend.engine.operations.base import Context


def test_because_both_directions() -> None:
    source = "Because the budget is fixed, officials shortened the timeline."
    pos = apply(source, Context())
    assert any("officials shortened the timeline because the budget is fixed" in c.text.lower() for c in pos)
    assert apply("The plan is clear.", Context()) == []


def test_while_although_to_though() -> None:
    source = "While the budget is fixed, officials shortened the timeline."
    pos = apply(source, Context())
    assert any(c.text.lower().startswith("officials shortened the timeline while the budget is fixed") for c in pos)
    assert any(", though the budget is fixed" in c.text.lower() for c in pos)
    source2 = "Although the budget is fixed, officials shortened the timeline."
    pos2 = apply(source2, Context())
    assert any(c.text.lower().startswith("officials shortened the timeline although the budget is fixed") or ", though the budget is fixed" in c.text.lower() for c in pos2)


def test_fronted_while_inside_clause_not_split_at_first_comma() -> None:
    source = "Because the forest stores carbon while communities rely on its timber, officials proposed a long protection plan."
    pos = apply(source, Context())
    assert pos
    candidate = pos[0].text.lower()
    assert candidate.startswith("officials proposed a long protection plan because the forest stores carbon while communities rely on its timber")
    assert "because the forest stores carbon, officials" not in candidate


def test_tail_to_front() -> None:
    source = "Officials shortened the timeline, because the budget is fixed."
    pos = apply(source, Context())
    assert any("officials shortened the timeline because the budget is fixed" in c.text.lower() for c in pos)


def test_because_reverse_direction() -> None:
    source = "Officials shortened the timeline because the budget is fixed."
    pos = apply(source, Context())
    assert any("because the budget is fixed, officials shortened the timeline" in c.text.lower() for c in pos)


# ---- STEP 4(c) guards, risk and meaning ----
def test_guard_reasons_and_protected_refusal() -> None:
    assert clause_reorder.guard_reasons("The plan is clear.", Context()) == ["no_clause_marker"]
    assert clause_reorder.guard_reasons("Because x, y.", Context()) == ["short_clause"]
    assert clause_reorder.guard_reasons(
        'Because the "budget" is fixed, officials shortened the timeline.', Context()
    ) == ["protected_token"]
    assert apply("The plan is clear.", Context()) == []


def test_every_candidate_preserves_meaning_voice_and_content() -> None:
    sources = (
        "Because the budget is fixed, officials shortened the timeline.",
        "While the budget is fixed, officials shortened the timeline.",
        "Although the budget is fixed, officials shortened the timeline.",
        "Officials shortened the timeline because the budget is fixed.",
        "Officials shortened the timeline, because the budget is fixed.",
    )
    for source in sources:
        candidates = apply(source, Context())
        assert candidates, source
        for candidate in candidates:
            assert candidate.risk in {0, 1}
            assert validators.preserve_voice(source, candidate.text)
            assert validators.validate(source, candidate.text, content_min=0.9, length_max=1.3)[0]
            assert meaning.check(source, candidate.text)[0]
            for token in ("budget", "fixed", "officials", "timeline"):
                assert token in candidate.text.lower()


def test_tail_though_can_move_back_to_front() -> None:
    source = "Officials shortened the timeline, though the budget is fixed."
    candidates = apply(source, Context())
    assert any(
        candidate.text.lower().startswith("while the budget is fixed, officials shortened")
        for candidate in candidates
    )
    assert any(
        candidate.text.lower().startswith("though the budget is fixed, officials shortened")
        for candidate in candidates
    )


def test_rewrite_removes_clause_tell_without_inventing_content() -> None:
    source = "Because the budget is fixed, officials shortened the timeline."
    result = humanize.rewrite(source, intensity="heavy", strength="heavy")
    for token in ("budget", "fixed", "officials", "timeline"):
        assert token in result["text"].lower()
