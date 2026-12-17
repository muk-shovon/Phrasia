"""Phase 2 reranker: hard filter, configurable weights, determinism."""
from __future__ import annotations

from typing import Any

from backend.core import rerank

SOURCE = (
    "The team met on Monday and agreed to delay the launch until the report "
    "was ready. The budget stayed at 40 thousand dollars."
)
NEAR = (
    "The team met on Monday and agreed to postpone the launch until the report "
    "was ready. The budget stayed at 40 thousand dollars."
)
FAR = (
    "On Monday the group gathered and chose to push the rollout back until the "
    "document was finished. The budget stayed at 40 thousand dollars."
)
HARD = (
    "The team met on Monday and agreed to delay the launch until the report "
    "was ready. The budget stayed at 44 thousand dollars."
)


class FakeDetector:
    """Returns fixed p(AI) per exact text, so weights can be tested in isolation."""

    def __init__(self, mapping: dict[str, float]) -> None:
        self.mapping = mapping

    def predict(self, text: str) -> dict[str, Any]:
        return {"p_ai": self.mapping.get(text, 0.5)}


def test_hard_violation_is_filtered_not_scored() -> None:
    result = rerank.rerank(SOURCE, [NEAR, HARD])
    assert [item.text for item in result.kept] == [NEAR]
    assert [item.text for item in result.dropped] == [HARD]
    assert "changed_number" in result.dropped[0].hard_codes


def test_all_hard_candidates_leave_an_empty_pool() -> None:
    result = rerank.rerank(SOURCE, [HARD])
    assert result.kept == []
    assert result.best is None


def test_weights_change_the_winner() -> None:
    detector = FakeDetector({NEAR: 0.60, FAR: 0.02})
    high_human = rerank.RerankWeights(human_probability=0.9)
    low_human = rerank.RerankWeights(human_probability=0.001)

    far_first = rerank.rerank(SOURCE, [NEAR, FAR], weights=high_human, detector=detector)
    assert far_first.kept[0].text == FAR

    near_first = rerank.rerank(SOURCE, [NEAR, FAR], weights=low_human, detector=detector)
    assert near_first.kept[0].text == NEAR


def test_human_probability_weight_is_well_above_the_old_composite_term() -> None:
    # The old composite weighted the AI-pattern signal at 0.06.
    assert rerank.DEFAULT_WEIGHTS["human_probability"] >= 0.30


def test_weights_from_dict_ignores_unknown_keys() -> None:
    weights = rerank.RerankWeights.from_dict({"meaning": 0.5, "bogus": 1.0})
    assert weights.meaning == 0.5
    assert weights.human_probability == rerank.DEFAULT_WEIGHTS["human_probability"]


def test_rerank_is_deterministic_and_deduped() -> None:
    detector = FakeDetector({NEAR: 0.3, FAR: 0.2})
    first = rerank.rerank(SOURCE, [NEAR, FAR, NEAR], detector=detector)
    second = rerank.rerank(SOURCE, [NEAR, FAR, NEAR], detector=detector)
    assert [item.text for item in first.kept] == [item.text for item in second.kept]
    assert len(first.kept) == 2


def test_components_cover_every_configured_weight() -> None:
    scored = rerank.score_candidate(SOURCE, NEAR, detector=FakeDetector({NEAR: 0.2}))
    assert set(rerank.DEFAULT_WEIGHTS) <= set(scored.components)
    assert 0.0 <= scored.score <= 100.0
    assert all(0.0 <= value <= 100.0 for value in scored.components.values())


def test_unchanged_candidate_scores_high_meaning_but_is_detectable() -> None:
    # The reranker itself does not require a change; the product's coverage
    # gate runs before it. This documents that boundary.
    scored = rerank.score_candidate(SOURCE, SOURCE, detector=FakeDetector({SOURCE: 0.9}))
    assert scored.components["meaning"] > 90
    assert scored.hard_codes == []
