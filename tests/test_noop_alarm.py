"""Aggressive+ must never silently return the same text."""
from __future__ import annotations

import logging

from backend.engine import humanize


def test_noop_alarm_logs_and_returns_reasons(caplog) -> None:
    source = "The plan is clear."
    with caplog.at_level(logging.WARNING, logger="backend.engine.humanize"):
        result = humanize.rewrite(source, intensity="ninja", strength="heavy")
    assert result["text"] == source
    assert result["meta"]["noop_alarm"] is True
    assert result["meta"]["few_edits_safe"] is True
    assert "Few edits were safe. Reasons:" in result["meta"]["warning"]
    assert result["warnings"] == [result["meta"]["warning"]]
    assert any("NO-OP ALARM at Aggressive+" in record.message for record in caplog.records)


def test_noop_alarm_present_when_fewer_than_half_change(caplog) -> None:
    source = (
        "The plan is clear. The door is open. "
        "The sky is blue and the road is long. The cup is full. The pen is red."
    )
    with caplog.at_level(logging.WARNING, logger="backend.engine.humanize"):
        result = humanize.rewrite(source, intensity="heavy", strength="heavy")
    changed = sum(1 for r in result["records"] if r["source"] != r["text"])
    assert changed < len(result["records"]) / 2
    assert result["meta"]["noop_alarm"] is True
