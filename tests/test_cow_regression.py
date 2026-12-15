"""Proposition/conservative-policy regression: cow fixture + simple cases.

The mocked model first returns the embellished synonym-heavy candidate;
the pipeline must not accept it as-is and must end with the minimal,
source-close candidate (or an unchanged natural sentence).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from backend.core import ai, fact_ledger, quality

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "cow_regression.json").read_text(encoding="utf-8")
)


def _run(source: str, answers: list[str]) -> tuple[str, int, list[int], list[str]]:
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        answer = answers[min(len(calls) - 1, len(answers) - 1)]
        return f"<p>{answer}</p>"

    result = ai.rewrite_document(source, chat_fn=chat, fallback=lambda paragraph: paragraph)
    return (*result, calls)  # type: ignore[return-value]


def test_prompt_carries_procedure_and_prohibitions() -> None:
    prompt = " ".join(ai.system_prompt().split())
    for phrase in (
        "Do not rewrite every sentence",
        "Do not replace ordinary words with unusual synonyms",
        "Do not add detail that is not in the source",
        "more specific unless the source already contains that specificity",
        "ornamental appositive",
        "nutritious, primarily, assorted, processed, domesticated or notable",
        "Prefer one clean structural change over many lexical substitutions",
        "Every eligible prose sentence must change",
        "Keep repeated nouns when repeating the noun is clearer",
        "read the complete rewrite against the original before returning it",
        "1. Understand the source paragraph",
        "2. Mark protected facts and propositions",
        "3. Identify every eligible prose sentence to rewrite",
        "4. Rewrite each with minimal necessary natural changes",
        "5. Check that no new detail, purpose, evaluation or relationship was added",
        "6. Check that ordinary words were not replaced by showy synonyms",
        "7. Check sentence rhythm and paragraph flow",
        "8. Return only the final text",
    ):
        assert phrase in prompt, phrase
    for stale in (
        "Rebuild every sentence",
        "Not one sentence may come back word for word",
        "every sentence must be worded and structured differently",
    ):
        assert stale not in prompt, stale


def test_cow_regression_rejects_embellished_candidate() -> None:
    source = FIXTURE["source"]
    out, done, fb, _reasons, calls = _run(source, [FIXTURE["embellished"], FIXTURE["minimal"]])
    assert len(calls) == 2  # embellished attempt + one repair, never resending the doc
    assert done == 1 and fb == []
    assert out != FIXTURE["embellished"]
    # The accepted text is source-close (a minimal/merged repair), never the
    # embellished synonym-cycling candidate.
    lowered = out.lower()
    for term in FIXTURE["forbidden_terms"]:
        assert term not in lowered, term
    for term in FIXTURE["required_terms"]:
        assert term in lowered, term
    # No ornamental-appositive pattern sprayed across the paragraph.
    assert len(re.findall(r",\s+a\s+[^,]+,", out)) <= 1
    # Not a word-by-word synonym replacement, and facts/list membership intact.
    assert quality.change_ratio(source, out) < 0.65
    assert fact_ledger.hard_issues(source, out) == []


def test_simple_natural_sentence_must_change_naturally() -> None:
    source = "The library opens on Sundays."
    changed = "On Sundays, the library opens."
    out, done, fb, _reasons, calls = _run(source, [changed])
    assert out == changed
    assert out != source
    assert done == 1 and fb == []
    assert len(calls) == 1


def test_milk_sentence_keeps_foods_without_embellishment() -> None:
    source = "Their milk provides the basis for foods like curd, butter, ghee and cheese."
    embellished = (
        "The nutritious milk they produce is commonly processed into dairy "
        "products such as curd, butter, ghee and cheese."
    )
    restructured = "Milk provides the basis for foods such as curd, butter, ghee and cheese."
    out, done, fb, _reasons, calls = _run(source, [embellished, restructured])
    assert len(calls) == 2
    assert "final audit" in calls[1] or "over-edited" in calls[1]
    assert out == restructured
    assert done == 1 and fb == []
    for term in ("nutritious", "processed", "dairy products"):
        assert term not in out.lower(), term
    for food in ("curd", "butter", "ghee", "cheese"):
        assert food in out.lower(), food


def test_weak_deletion_of_nourishing_is_rejected_and_repaired() -> None:
    source = "It gives us milk, which is a nourishing food."
    weak = "It gives us milk, which is a food."
    hint = ai._final_audit_hint(source, weak)
    assert hint is not None and "weak deletion" in hint
    good = "It gives us milk. The milk is nourishing."
    out, done, fb, _reasons, calls = _run(source, [weak, good])
    assert len(calls) == 2
    assert "weak deletion" in calls[1]
    assert out == good
    assert done == 1 and fb == []
    assert "nourishing" in out.lower()


def test_oxen_sentence_is_preserved_without_new_use() -> None:
    source = "The males, known as oxen, are harnessed to pull carts."
    changed = "Male cows are harnessed as oxen to pull carts."
    out, done, fb, _reasons, _calls = _run(source, [changed])
    assert out == changed
    assert done == 1 and fb == []
    for term in ("oxen", "harnessed", "carts"):
        assert term in out.lower(), term


def test_kafka_name_is_preserved() -> None:
    source = "The report uses Kafka as the message backbone."
    changed = "Kafka is used as the message backbone in the report."
    out, done, fb, _reasons, _calls = _run(source, [changed])
    assert "Kafka" in out
    assert out == changed
    assert done == 1 and fb == []


def test_cell_reference_placeholder_is_preserved() -> None:
    source = "Use `$A$1` when you need an absolute cell reference."
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        return "<p>When you need an absolute cell reference, use [PHRASIA_PROTECT_0].</p>"

    out, done, fb, _reasons = ai.rewrite_document(
        source, chat_fn=chat, fallback=lambda paragraph: paragraph
    )
    assert "$A$1" in out
    assert "[PHRASIA_PROTECT" not in out
    assert done == 1 and fb == []
