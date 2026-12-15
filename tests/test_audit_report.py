"""STEP 5: two-pass audit with surviving tells and an informal hold."""
from __future__ import annotations

import pytest

from backend.engine import humanize
from backend.engine.operations.base import Candidate, Context

OPTIONS = {"replace_dashes": True, "straight_quotes": True}
AUDIT_KEYS = {
    "first_rewrite", "final", "held", "next_round_targets",
    "next_round_sentences", "second_round_changes", "sentences",
}
TELL_KEYS = {"id", "section", "name", "snippet", "span"}


def _rewrite(text: str) -> dict[str, object]:
    return humanize.rewrite(text, intensity="heavy", strength="heavy")


def test_audit_exposes_first_rewrite_final_and_tell_ids() -> None:
    source = "This is really crucial."
    result = _rewrite(source)
    audit = result["audit"]
    assert set(audit) == AUDIT_KEYS
    assert audit["first_rewrite"] == "This is crucial."
    assert audit["final"] == result["text"] == "This is crucial."
    assert audit["held"] is False
    assert [tell["id"] for tell in audit["next_round_targets"]] == ["vague-evaluator"]
    assert audit["next_round_sentences"] == [1]
    assert audit["second_round_changes"] == []

    row = audit["sentences"][0]
    assert set(row) == {"source_ids", "source", "first", "final", "surviving_tells"}
    assert row["source"] == source
    assert row["first"] == "This is crucial."
    assert row["final"] == "This is crucial."
    assert [tell["id"] for tell in row["surviving_tells"]] == ["vague-evaluator"]
    for tell in row["surviving_tells"] + audit["next_round_targets"]:
        assert set(tell) == TELL_KEYS
        assert tell["id"]
        assert len(tell["span"]) == 2


def test_second_round_only_changes_sentences_with_surviving_tells(monkeypatch: pytest.MonkeyPatch) -> None:
    source = "This is a game-changer. The sky is blue."
    original = humanize.operations.candidates

    def candidates(text: str, context: Context | None = None) -> list[Candidate]:
        if (
            context is not None
            and ":round2:" in str(context.seed)
            and text.strip() == "This is a game-changer."
        ):
            return [Candidate("This is a game changer.", "test-only", risk=1)]
        return original(text, context)

    monkeypatch.setattr(humanize.operations, "candidates", candidates)
    audit = _rewrite(source)["audit"]

    assert [tell["id"] for tell in audit["next_round_targets"]] == ["marketing-cliche"]
    assert audit["next_round_sentences"] == [1]
    assert audit["first_rewrite"] == source
    assert audit["final"] == "This is a game changer. The sky is blue."
    assert audit["second_round_changes"] == ["This is a game changer."]
    first, clean = audit["sentences"]
    assert first["first"] == "This is a game-changer."
    assert first["final"] == "This is a game changer."
    assert first["surviving_tells"] == []
    assert clean["first"] == clean["final"] == "The sky is blue."


def test_review_only_tell_survives_the_second_round() -> None:
    source = "The crucial plan works well."
    audit = _rewrite(source)["audit"]
    assert [tell["id"] for tell in audit["next_round_targets"]] == ["vague-evaluator"]
    assert audit["final"] == source
    assert audit["second_round_changes"] == []
    assert [tell["id"] for tell in audit["sentences"][0]["surviving_tells"]] == ["vague-evaluator"]


def test_informal_hold_keeps_text_and_records_the_hold() -> None:
    source = "btw, it is important to note that this works."
    result = _rewrite(source)
    report = result["report"]
    audit = result["audit"]
    assert report["reason"] == "informal register"
    assert audit["held"] is True
    assert audit["first_rewrite"] == audit["final"] == result["text"] == source
    assert audit["next_round_targets"]
    assert audit["next_round_sentences"] == [1]
    assert audit["second_round_changes"] == []
    assert [tell["id"] for tell in audit["sentences"][0]["surviving_tells"]] == ["important-to-note"]


def test_audit_is_deterministic() -> None:
    source = "This is really crucial. The plan is essential."
    first = _rewrite(source)["audit"]
    second = _rewrite(source)["audit"]
    assert first == second
