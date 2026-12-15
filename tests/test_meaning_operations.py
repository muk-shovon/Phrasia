"""Meaning guard + operation modules."""
from __future__ import annotations

from backend.engine import meaning
from backend.engine.operations import apply_operation, candidates
from backend.engine.operations.base import Context


def test_meaning_guard_rejects_changed_number_and_voice() -> None:
    ok, reasons = meaning.check("The report has 42 pages.", "The report has 99 pages.")
    assert not ok and "critical" in reasons
    ok, reasons = meaning.check("The report was written by Ada.", "Ada wrote the report.")
    assert not ok and "voice" in reasons
    ok, reasons = meaning.check("The plan is clear.", "The plan is clear.")
    assert ok


def test_operations_never_change_voice() -> None:
    ctx = Context(tone="casual")
    for op in ("generic","synonym","clause","appositive","participial","split","merge","list","opening","plain_writing","keep"):
        for cand in apply_operation(op, "The report was written by Ada.", ctx):
            assert "Ada wrote the report" not in cand.text
    for cand in candidates("The plan is clear and simple.", ctx):
        assert cand.operation
