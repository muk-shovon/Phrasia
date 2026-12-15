"""Phase 5: quality signals, candidate ranking and explicit alternatives."""
from __future__ import annotations

import pytest

from backend.core import ai, alternatives, quality
from backend.core import fact_ledger, groq

SOURCE = (
    "Remote teams often find it hard to agree on minor decisions. "
    "Furthermore, a shared document can serve as a single source of truth "
    "for the whole team."
)
STRICT = (
    "Remote teams often find it hard to agree on small choices. "
    "A shared document can also give the whole team one reliable place to look."
)
OVER_EDITED = (
    "People who work apart regularly struggle to settle tiny choices, and that "
    "slows everything down. Meanwhile, one common document acts as a dependable "
    "reference the entire group trusts."
)
SOME_OTHERS = (
    "Some employees may feel disconnected from their teams, while others "
    "struggle to balance work responsibilities with personal life."
)


def test_quality_signals_are_separate_and_bounded() -> None:
    value = quality.signals(SOURCE, STRICT, purpose="business", register="conversational")
    for name in (
        "meaning_score",
        "grammar_score",
        "naturalness_score",
        "structure_score",
        "style_fit_score",
        "ai_pattern_score",
        "over_edit_score",
    ):
        number = getattr(value, name)
        assert 0 <= number <= 100
    assert 0 <= quality.composite_score(value) <= 100


def test_strict_accepted_candidate_stays_top_tier() -> None:
    assert ai._strict_accept(SOURCE, STRICT) is not None
    assert ai._strict_accept(SOURCE, OVER_EDITED) is not None
    ranked = ai._rank_pool(
        SOURCE,
        [(STRICT, "ai"), (OVER_EDITED, "ai"), (SOURCE, "local")],
        strength="standard",
    )
    assert ranked
    assert ranked[0].text == STRICT
    assert ranked[0].provider == "ai"
    assert all(ai._strict_accept(SOURCE, item.text) for item in ranked)


def test_over_edited_candidate_loses_to_natural_candidate() -> None:
    natural = quality.signals(SOURCE, STRICT)
    edited = quality.signals(SOURCE, OVER_EDITED)
    assert edited.over_edit_score > natural.over_edit_score
    ranked = quality.rank(SOURCE, [(OVER_EDITED, "ai"), (STRICT, "ai")])
    assert ranked[0].text == STRICT


def test_ranking_is_deterministic_for_a_fixed_input() -> None:
    pool = [(STRICT, "ai"), (OVER_EDITED, "ai"), (SOURCE, "local")]
    first = [item.text for item in quality.rank(SOURCE, pool)]
    second = [item.text for item in quality.rank(SOURCE, pool)]
    assert first == second


def test_ranking_does_not_chase_the_lowest_ai_pattern_score_alone() -> None:
    # A candidate with fewer scanned tells must still lose when its meaning
    # and naturalness are worse.
    awkward = (
        "In order to facilitate agreement on minor decisions, remote teams "
        "utilize shared documents; furthermore, said documents function as a "
        "singular authoritative reference point for the entirety of the team."
    )
    awkward_signals = quality.signals(SOURCE, awkward)
    natural_signals = quality.signals(SOURCE, STRICT)
    ranked = quality.rank(SOURCE, [(awkward, "ai"), (STRICT, "ai")])
    assert ranked[0].text == STRICT
    assert (
        quality.composite_score(natural_signals)
        > quality.composite_score(awkward_signals)
    )


def test_unsafe_alternative_never_appears(monkeypatch: pytest.MonkeyPatch) -> None:
    source = "The report has 12 pages and Maria signed it."
    unsafe = "The report has 15 pages and Maria signed it."

    monkeypatch.setattr(groq, "configured", lambda: True)
    monkeypatch.setattr(alternatives, "_groq_candidate", lambda *a, **k: unsafe)
    monkeypatch.setattr(alternatives, "_local_candidates", lambda *a, **k: [unsafe])

    result = alternatives.generate(source, intent="natural", use_groq=True)
    assert all("15" not in item["text"] for item in result["alternatives"])


def test_at_least_two_distinct_valid_alternatives() -> None:
    result = alternatives.generate(SOME_OTHERS, intent="natural", use_groq=False)
    texts = [item["text"] for item in result["alternatives"]]
    assert len(texts) >= 2
    assert len(set(texts)) == len(texts)
    for text in texts:
        assert ai.validate_candidate(SOME_OTHERS, text)
        assert not fact_ledger.hard_issues(SOME_OTHERS, text)


def test_alternatives_cover_the_three_intents() -> None:
    for intent in alternatives.INTENTS:
        result = alternatives.generate(SOME_OTHERS, intent=intent, use_groq=False)
        assert result["intent"] == intent
        for item in result["alternatives"]:
            assert item["intent"] == intent
            assert item["provider"] in {"ai", "local"}


def test_alternatives_use_at_most_one_groq_call(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str]] = []

    def fake_chat(system: str, user: str) -> str:
        calls.append((system, user))
        return "<p>Teams can share updates and stay connected through digital tools.</p>"

    monkeypatch.setattr(groq, "configured", lambda: True)
    monkeypatch.setattr(groq, "chat", fake_chat)

    result = alternatives.generate(
        "Through digital tools, employees can share updates with their teams.",
        intent="natural",
        limit=5,
        use_groq=True,
    )
    assert len(calls) == 1
    assert result["count"] >= 1


def test_groq_alternatives_are_not_called_without_a_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def fake_chat(system: str, user: str) -> str:
        calls.append(user)
        return "<p>Teams can share updates through digital tools.</p>"

    monkeypatch.setattr(groq, "configured", lambda: False)
    monkeypatch.setattr(groq, "chat", fake_chat)
    alternatives.generate(SOME_OTHERS, intent="natural", use_groq=True)
    assert calls == []


def test_alternatives_request_normalises_intent() -> None:
    from backend.api.schemas import AlternativesRequest

    assert AlternativesRequest(text="hello world").intent == "natural"
    assert AlternativesRequest(text="hello world", intent="CONCISE").intent == "concise"
    assert AlternativesRequest(text="hello world", intent="nonsense").intent == "natural"


def test_alternatives_endpoint_returns_ranked_valid_options(
    client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(groq, "configured", lambda: False)
    response = client.post(
        "/api/humanize/alternatives",
        json={"text": SOME_OTHERS, "intent": "natural", "limit": 3},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["intent"] == "natural"
    assert body["count"] == len(body["alternatives"])
    assert body["count"] >= 2
    for item in body["alternatives"]:
        assert item["provider"] == "local"
        assert ai.validate_candidate(SOME_OTHERS, item["text"])
        assert not fact_ledger.hard_issues(SOME_OTHERS, item["text"])
        assert set(item["quality"]) == {
            "meaning_score",
            "grammar_score",
            "naturalness_score",
            "structure_score",
            "style_fit_score",
            "ai_pattern_score",
            "over_edit_score",
        }
