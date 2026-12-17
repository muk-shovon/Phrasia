"""Phase 2 N-best mechanics: adaptive rounds, budget, duplicate cache.

Provider calls are faked here, as in the rest of the unit suite. The eval
benchmark never mocks the provider; this file tests plumbing only.
"""
from __future__ import annotations

import pytest

from backend.core import ai

SOURCE = (
    "Remote teams often struggle to stay aligned on small decisions. "
    "Furthermore, a shared document can serve as a single source of truth for "
    "the whole team, ensuring that everyone has access to the latest updates."
)
FIRST = (
    "Remote teams often find it hard to agree on minor decisions. "
    "Furthermore, a shared document can serve as a single source of truth for "
    "the whole team, ensuring that everyone has access to the latest updates."
)
SECOND = (
    "Remote teams often find it hard to agree on minor decisions. "
    "A shared document can also give the whole team one reliable place for "
    "the latest updates."
)


def _fallback(paragraph: str) -> str:
    return paragraph


def test_candidate_rounds_are_adaptive_and_budget_capped() -> None:
    assert ai._candidate_rounds_for(50, 3, ai._Budget()) == 1
    assert ai._candidate_rounds_for(120, 3, ai._Budget()) == 2
    assert ai._candidate_rounds_for(400, 3, ai._Budget()) == 3
    assert ai._candidate_rounds_for(400, 3, ai._Budget(1)) == 1
    assert ai._candidate_rounds_for(400, 1, ai._Budget()) == 1


def test_budget_stops_at_its_limit() -> None:
    budget = ai._Budget(2)
    assert budget.take() and budget.take()
    assert budget.remaining() == 0
    assert not budget.take()
    assert budget.used == 2


def test_extra_candidate_round_is_requested(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ai, "_candidate_rounds_for", lambda words, configured, budget: 2)
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        return f"<p>{FIRST if len(calls) == 1 else SECOND}</p>"

    out, done, fallback_indexes, _reasons = ai.rewrite_document(
        SOURCE, chat_fn=chat, fallback=_fallback, n_candidates=2
    )
    stats = ai.last_stats()
    assert len(calls) == 2
    assert "clearly different structure" in calls[1]
    assert stats["extra_candidate_calls"] == 1
    assert stats["candidate_rounds"] == 2
    assert fallback_indexes == []
    assert done >= 1
    assert SECOND in out or FIRST in out


def test_provider_budget_blocks_the_extra_round(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ai, "_candidate_rounds_for", lambda words, configured, budget: 2)
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        return f"<p>{SECOND}</p>"

    _out, _done, _fb, _reasons = ai.rewrite_document(
        SOURCE,
        chat_fn=chat,
        fallback=_fallback,
        n_candidates=2,
        max_provider_calls=0,
    )
    assert len(calls) == 1
    assert ai.last_stats()["extra_candidate_calls"] == 0


def test_duplicate_paragraphs_are_rewritten_once() -> None:
    text = SOURCE + "\n\n" + SOURCE
    calls: list[str] = []

    def chat(system: str, user: str) -> str:
        calls.append(user)
        return f"<p>{SECOND}</p>"

    out, done, fallback_indexes, _reasons = ai.rewrite_document(
        text, chat_fn=chat, fallback=_fallback
    )
    stats = ai.last_stats()
    assert len(calls) == 1
    assert stats["cached_paragraphs"] == 1
    assert out.count(SECOND) == 2
    assert fallback_indexes == []
    assert done == 1


def test_rerank_weights_reorder_the_pool() -> None:
    from backend.core import rerank

    pool = [(FIRST, "ai"), (SECOND, "ai")]
    plain = ai._rank_pool(SOURCE, list(pool))
    weighted = ai._rank_pool(
        SOURCE, list(pool), rerank_weights=dict(rerank.DEFAULT_WEIGHTS)
    )
    assert plain and weighted
    # The safety prefix is unchanged; only the clean head can move.
    assert weighted[0].key[:5] == (0, 0, 0, 0, 0)
