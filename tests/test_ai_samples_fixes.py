"""STEP 3 fixes: stock openers, leverage, and grammar guards from the samples."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from backend.engine import humanize, sentences, validators
from backend.engine.operations import clause_reorder, participial
from backend.engine.operations.base import Context
from backend.engine.operations.split_merge import split

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = sorted((ROOT / "tests" / "fixtures").glob("ai_sample_*.txt"))
BAD_FRAGMENTS = (
    "which is delving",
    "which is preparing",
    "which is tracking",
    "which is forming",
    "While Producing",
    ", Regular volunteer",
    ". Foster collaboration",
)


def _rewrite(text: str) -> str:
    return humanize.rewrite(
        text, tone="casual", strength="medium", intensity="medium", variation=0
    )["text"]


def test_repeated_furthermore_moreover_openers_are_dropped() -> None:
    source = (
        "Nurses in Leeds chart better with shared notes. "
        "Furthermore, the clinic reports fewer errors in 2024. "
        "Moreover, staff trust the process. "
        "The team did not change the rota."
    )
    output = _rewrite(source)
    assert not re.search(r"\b(?:Furthermore|Moreover),", output)
    assert "2024" in output
    assert "did not" in output
    assert all(validators.grammar_sanity(part) for part in sentences.texts(output))


def test_long_in_todays_stock_opener_is_dropped() -> None:
    source = (
        "In today's fast-paced world, nurses in Leeds chart better with shared notes "
        "because the clinic needs clean records for every ward round, every handover, "
        "and every follow-up visit."
    )
    output = _rewrite(source)
    assert "fast-paced world" not in output
    assert "Leeds" in output
    assert all(validators.grammar_sanity(part) for part in sentences.texts(output))


def test_leverage_becomes_use_in_sample_sentences() -> None:
    source = (
        "Small teams can leverage shared notes. "
        "Leveraging templates helps the team. "
        "The clinic leverages the rota every week."
    )
    output = _rewrite(source)
    assert "leverage" not in output.lower()
    assert "leveraging" not in output.lower()
    assert "employ" not in output.lower()
    assert "apply" not in output.lower()
    assert "use" in output.lower()
    assert all(validators.grammar_sanity(part) for part in sentences.texts(output))


def test_financial_leverage_and_quotes_do_not_change() -> None:
    finance = _rewrite(
        "The fund uses financial leverage, and the debt ratio stayed at 2:1 in 2024."
    )
    assert "financial leverage" in finance
    assert "2:1" in finance
    assert "2024" in finance

    quoted = _rewrite('She said "leverage the data" in the meeting notes.')
    assert '"leverage the data"' in quoted


def test_gerund_subject_is_not_relativised() -> None:
    source = "Furthermore, delving into course materials can foster a deeper understanding."
    assert participial.apply(source, Context()) == []
    output = _rewrite(source)
    assert "which is delving" not in output
    assert all(validators.grammar_sanity(part) for part in sentences.texts(output))


def test_imperative_fragment_is_not_a_split_clause() -> None:
    source = (
        "Leveraging cutting-edge tools can improve productivity "
        "and foster collaboration across diverse teams."
    )
    assert split(source, Context()) == []


def test_clause_fronting_keeps_sentence_case() -> None:
    source = "Regular volunteer days foster connection while producing fresh food."
    candidates = clause_reorder.apply(source, Context())
    assert candidates
    for candidate in candidates:
        assert not re.search(r"\bWhile [A-Z]", candidate.text)
        assert ", Regular" not in candidate.text
    assert any(
        candidate.text.startswith("While producing fresh food, regular")
        for candidate in candidates
    )


@pytest.mark.parametrize("path", SAMPLES, ids=lambda path: path.name)
def test_sample_after_outputs_have_no_leverage_or_bad_fragments(path: Path) -> None:
    output = _rewrite(path.read_text(encoding="utf-8"))
    lowered = output.lower()
    assert "leverage" not in lowered, (path.name, output)
    assert not re.search(r"\b(?:Furthermore|Moreover),", output), (path.name, output)
    for fragment in BAD_FRAGMENTS:
        assert fragment not in output, (path.name, fragment, output)
    assert all(
        validators.grammar_sanity(part) for part in sentences.texts(output)
    ), (path.name, output)
