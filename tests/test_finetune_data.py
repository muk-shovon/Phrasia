"""Phase 4 gate artifacts: meaning-safe preference-data construction."""
from __future__ import annotations

from eval.finetune_data import build_dataset, license_basis, select_pairs

ROW = {
    "id": "dev-test-01",
    "text": "The team made a decision to utilize the new method in March.",
    "split": "dev",
    "source_type": "human",
    "provenance": "public_domain",
}


def _scored(text: str, score: float, **overrides):
    item = {
        "text": text,
        "provider": "local",
        "intent": "natural",
        "score": score,
        "components": {"human_probability": score},
        "hard_codes": [],
        "soft_codes": [],
        "fact_recall": 1.0,
    }
    item.update(overrides)
    return item


def test_select_pairs_keeps_only_meaning_safe_candidates() -> None:
    sft, pairs = select_pairs(
        ROW,
        [
            _scored("The team decided to use the new method in March.", 90.0),
            _scored("The team used a different approach in April.", 80.0),
            _scored("The team changed every number in March.", 99.0,
                    hard_codes=["changed_number"]),
            _scored("The team picked the new method in March.", 85.0,
                    fact_recall=0.50),
            _scored(ROW["text"], 100.0),  # unchanged copy is not a rewrite
        ],
        min_margin=5.0,
        dataset_sha256="abc123",
    )
    assert sft is not None
    assert sft["messages"][-1]["content"] == (
        "The team decided to use the new method in March."
    )
    assert len(pairs) == 1
    pair = pairs[0]
    assert pair["chosen"] == "The team decided to use the new method in March."
    assert pair["rejected"] == "The team used a different approach in April."
    assert pair["metadata"]["margin"] == 10.0
    assert pair["metadata"]["chosen"]["hard_codes"] == []
    assert pair["metadata"]["license_basis"].startswith("Public domain")
    assert "No user data" in pair["metadata"]["consent_basis"]
    assert "not a human preference" in pair["metadata"]["label_source"]


def test_select_pairs_respects_margin_and_unknown_provenance() -> None:
    sft, pairs = select_pairs(
        ROW,
        [
            _scored("The team decided to use the new method in March.", 90.0),
            _scored("The team chose the new method in March.", 89.5),
        ],
        min_margin=1.0,
    )
    assert sft is not None  # SFT needs only a choice, DPO needs a margin
    assert pairs == []

    unknown = {**ROW, "provenance": "scraped_unknown"}
    assert license_basis(unknown) == ""
    assert select_pairs(unknown, [_scored("Anything else.", 99.0)]) == (None, [])


def test_build_dataset_excludes_heldout_and_unknown_sources() -> None:
    calls: list[str] = []

    def fake_candidates(source: str, intent: str):
        calls.append(intent)
        if intent == "natural":
            return [
                {"text": "The team decided to use the new method in March.",
                 "provider": "local", "intent": intent},
                {"text": "The team chose to use the new method in March.",
                 "provider": "local", "intent": intent},
            ]
        return []

    heldout = {**ROW, "id": "heldout-01", "split": "heldout"}
    unknown = {**ROW, "id": "unknown-01", "provenance": "unknown"}
    sft, preferences, summary = build_dataset(
        [ROW, heldout, unknown],
        candidate_fn=fake_candidates,
        intents=("natural",),
        min_margin=0.0,
        dataset_sha256="deadbeef",
    )
    assert calls == ["natural"]  # only the eligible dev row was generated for
    assert summary["counts"]["skipped_not_dev"] == 1
    assert summary["counts"]["skipped_provenance"] == 1
    assert all(
        item["metadata"]["split"] == "dev" for item in sft + preferences
    )
    assert all(
        item["metadata"]["chosen"]["hard_codes"] == []
        for item in preferences
    )
    assert "No user data" in summary["privacy"]
    assert summary["totals"]["preference_prompts"] <= 1
