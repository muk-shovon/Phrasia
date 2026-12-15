"""STEP 6: fresh paragraphs exercise Aggressive+ without special cases."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

import pytest

from backend.engine import humanize, sentences, validators
from backend.engine.skill import scan as skill_scan

OPTIONS: dict[str, Any] = {"replace_dashes": True, "straight_quotes": True}
STRONG_IDS = {
    key for key, entry in skill_scan.entries().items()
    if entry.get("gating") == "strong"
}


@dataclass(frozen=True)
class Paragraph:
    name: str
    text: str
    protected: tuple[str, ...] = ()
    numbers: tuple[str, ...] = ()
    names: tuple[str, ...] = ()
    negations: tuple[str, ...] = ()
    items: tuple[str, ...] = ()


PARAGRAPHS = (
    Paragraph(
        name="academic",
        text=(
            "It is important to note that Dr. Lena reviewed the survey on 12 May. "
            "The results highlight a 12% rise in 2024. "
            "This serves as a useful check on the model. "
            "The team did not claim causality. "
            "The log at https://example.org/survey stayed available."
        ),
        protected=("https://example.org/survey",),
        numbers=("12 May", "12%", "2024"),
        names=("Dr. Lena",),
        negations=("did not claim causality",),
    ),
    Paragraph(
        name="marketing",
        text=(
            "The notebook is not only light but also quiet. "
            "It was showcased in a store for Ana. "
            "The screen — bright and sharp — helps Dana read in sunlight. "
            "Users get: a case, a pen, and a two-year warranty. "
            "The code [4, 9] was printed."
        ),
        protected=("[4, 9]",),
        numbers=("two-year", "4, 9"),
        names=("Ana", "Dana"),
        items=("a case", "a pen", "two-year warranty"),
    ),
    Paragraph(
        name="technical",
        text=(
            "The parser serves as a gate for incoming files. "
            "It is important to note that the parser does not delete user data. "
            "The update reduces latency by 18 ms and supports UTF-8. "
            "Steps: install the package, set the key, and run the check. "
            "The token was valid."
        ),
        protected=("18 ms",),
        numbers=("18 ms", "UTF-8"),
        negations=("does not delete user data",),
        items=("install the package", "set the key", "run the check"),
    ),
    Paragraph(
        name="science",
        text=(
            "These results highlight a link between sleep and recall. "
            "It is important to note that the sample included 240 adults. "
            "This serves as a check on the method. "
            "The result does not prove causation. "
            'Dr. Lena followed the quote "keep this exact".'
        ),
        protected=('"keep this exact"',),
        numbers=("240 adults",),
        names=("Dr. Lena",),
        negations=("does not prove causation",),
    ),
    Paragraph(
        name="travel",
        text=(
            "The inn sits near the old town and offers a courtyard. "
            "It is not only quiet but also close to the station. "
            "The rooms — small and clean — face the garden. "
            "Guests get breakfast, Wi-Fi, and a map. "
            "The staff never enters a room before checkout."
        ),
        numbers=("Wi-Fi",),
        negations=("never enters a room before checkout",),
        items=("breakfast", "Wi-Fi", "a map"),
    ),
    Paragraph(
        name="story",
        text=(
            "The letter arrived in 2024, marking the end of a long silence. "
            "It is important to note that Noah kept every page. "
            "The box held a map, a note, and a coin. "
            "This serves as a clue. "
            "He never opened the final envelope."
        ),
        numbers=("2024",),
        names=("Noah",),
        negations=("never opened the final envelope",),
        items=("a map", "a note", "a coin"),
    ),
)


def _rewrite(text: str, variation: int = 0) -> dict[str, Any]:
    return humanize.rewrite(
        text, intensity="aggressive", strength="heavy", variation=variation
    )


def _strong_tells(text: str) -> Counter[str]:
    return Counter(
        str(tell["id"])
        for tell in skill_scan.scan(text, OPTIONS, gated=False)
        if str(tell["id"]) in STRONG_IDS
    )


def _colon_prefixes(text: str) -> set[str]:
    return {
        match.group(1).strip().lower()
        for match in re.finditer(r"([A-Za-z][A-Za-z -]{0,24}):(?=\s)", text)
    }


@pytest.mark.parametrize("case", PARAGRAPHS, ids=lambda case: case.name)
def test_fresh_paragraph_preserves_anchors_and_grammar(case: Paragraph) -> None:
    output = _rewrite(case.text)["text"]
    lowered = output.lower()
    for group in (case.protected, case.numbers, case.names, case.negations, case.items):
        for anchor in group:
            assert anchor.lower() in lowered, (case.name, anchor, output)
    assert all(validators.grammar_sanity(part) for part in sentences.texts(output)), output


@pytest.mark.parametrize("case", PARAGRAPHS, ids=lambda case: case.name)
def test_fresh_paragraph_adds_no_colon_before_non_list(case: Paragraph) -> None:
    output = _rewrite(case.text)["text"]
    assert output.count(":") <= case.text.count(":")
    assert _colon_prefixes(output) <= _colon_prefixes(case.text)


@pytest.mark.parametrize("case", PARAGRAPHS, ids=lambda case: case.name)
def test_fresh_paragraph_aggressive_rate_and_strong_tell_drop(case: Paragraph) -> None:
    result = _rewrite(case.text)
    records = result["records"]
    changed = sum(
        1 for record in records
        if str(record["text"]).strip() != str(record["source"]).strip()
    )
    # Conservative policy: no fixed rewrite percentage — clean sentences and
    # real anchor lists stay; every non-triad strong tell must be gone.
    assert changed / max(len(records), 1) >= 0.4, (case.name, result["text"])
    # meta.noop_alarm is the legacy aggressive-rate heuristic; under the
    # conservative policy it may legitimately fire (informational only).

    found = sum(_strong_tells(case.text).values())
    left_tells = _strong_tells(result["text"])
    assert found > 0, case.name
    left_non_triad = sum(v for k, v in left_tells.items() if k != "triad-sentence")
    assert left_non_triad == 0, (case.name, dict(left_tells), result["text"])
    if "triad-sentence" in left_tells:
        # A remaining triad is acceptable only for a real anchor list.
        assert case.items, (case.name, result["text"])


@pytest.mark.parametrize("variation", (0, 7))
def test_fresh_paragraphs_are_deterministic_per_seed(variation: int) -> None:
    for case in PARAGRAPHS:
        first = _rewrite(case.text, variation)
        second = _rewrite(case.text, variation)
        assert first["text"] == second["text"], case.name
        assert first["audit"] == second["audit"], case.name
