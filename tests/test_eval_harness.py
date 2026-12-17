"""Tests for the evaluation harness (separate from product unit tests).

These tests never call a provider. The integration test runs the real local
engine on two short prompts, which is the same path the smoke gate uses.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval import compare, gate, scoring
from eval.change import change_metrics
from eval.config import DEFAULTS, config_hash, load_config
from eval.dataset import counts, load_dataset, select_rows, validate_dataset
from eval.detectors.proxy import ProxyDetector
from eval.fluency import grammar_errors, perplexity, readability
from eval.meaning import ledger_metrics
from eval.run import run as run_eval

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "eval" / "data" / "prompts.v1.jsonl"


def test_dataset_is_versioned_and_has_the_required_coverage() -> None:
    summary = validate_dataset(DATASET, minimum=200)
    assert summary["total"] >= 200
    assert summary["by_source_type"]["human"] > 0
    assert summary["by_source_type"]["ai"] > 0
    assert summary["by_split"]["heldout"] > 0
    assert set(summary["by_length_bucket"]) == {"short", "medium", "long"}
    for domain in ("academic", "business", "marketing", "technical", "email", "blog", "non_native"):
        assert summary["by_domain"].get(domain, 0) > 0


def test_dataset_rows_are_clean_and_within_the_product_cap() -> None:
    rows = load_dataset(DATASET)
    for row in rows:
        assert row["word_count"] <= 5000
        assert "\ufffd" not in row["text"], row["id"]
        assert row["text"] == " ".join(row["text"].split())
        assert row["split"] in {"dev", "heldout"}


def test_smoke_subset_is_frozen_dev_rows() -> None:
    config = load_config(ROOT / "configs" / "smoke.yaml")
    rows = load_dataset(DATASET)
    selected = select_rows(rows, config["run"])
    assert len(selected) == 20
    assert all(row["split"] == "dev" for row in selected)
    assert len({row["id"] for row in selected}) == 20


def test_select_rows_rejects_unknown_smoke_ids() -> None:
    rows = load_dataset(DATASET)
    with pytest.raises(ValueError):
        select_rows(rows, {"split": "dev", "subset": "smoke", "smoke_ids": ["nope"]})


def test_config_hash_is_stable_and_sensitive() -> None:
    config = load_config(ROOT / "configs" / "baseline.yaml")
    first = config_hash(config)
    assert first == config_hash(load_config(ROOT / "configs" / "baseline.yaml"))
    changed = json.loads(json.dumps(config))
    changed["run"]["seed"] = 999
    assert config_hash(changed) != first


def test_config_rejects_a_missing_dataset(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text("dataset: eval/data/does-not-exist.jsonl\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        load_config(path)


def test_change_metrics_distinguish_identical_from_rewritten() -> None:
    source = "The nurse starts at 8:30 and the handover takes 20 minutes."
    same = change_metrics(source, source)
    assert same["identical"] is True
    assert same["changed_share"] == 0.0
    assert same["sentence_changed_rate"] == 0.0

    changed = change_metrics(source, "At 8:30 the nurse starts, and handover takes 20 minutes.")
    assert changed["identical"] is False
    assert changed["changed_share"] > 0.0
    assert changed["sentence_changed_rate"] == 1.0


def test_ledger_metrics_count_hard_and_soft_issues() -> None:
    source = "The visit is on 12 March and costs $40 for 3 people."
    candidate = "The visit is on 13 March and costs $40 for 3 people."
    metrics = ledger_metrics(source, candidate)
    assert metrics["hard"] >= 1
    assert "changed_date" in metrics["hard_codes"]
    assert 0.0 <= metrics["fact_recall"] <= 1.0

    clean = ledger_metrics(source, "On 12 March, the visit costs $40 for 3 people.")
    assert clean["hard"] == 0
    assert clean["fact_recall"] == 1.0


def test_fluency_metrics_are_finite_and_negative_delta_is_an_improvement() -> None:
    source = "He bought a apple yesterday."
    candidate = "He bought an apple yesterday."
    assert grammar_errors(source) >= 1
    assert grammar_errors(candidate) == 0
    assert readability(candidate)["flesch_reading_ease"] is not None
    assert perplexity(candidate) is not None


def test_proxy_detector_is_labelled_as_a_heuristic() -> None:
    result = ProxyDetector(threshold=40.0).detect(
        "Furthermore, it is important to note that this is vital."
    )
    assert result["name"] == "internal_proxy"
    assert result["kind"] == "heuristic_signal"
    assert "not a commercial detector" in result["note"].lower()
    assert isinstance(result["passed"], bool)


def test_bootstrap_ci_is_deterministic_and_brackets_the_point() -> None:
    values = [0.1, 0.2, 0.3, 0.4, 0.5]
    first = scoring.bootstrap_ci(values, iterations=200, seed=7)
    second = scoring.bootstrap_ci(values, iterations=200, seed=7)
    assert first == second
    point, low, high = first
    assert low <= point <= high


def _summary(hard: float, recall: float, error: float = 0.0) -> dict:
    def block(value: float) -> dict:
        return {"value": value, "ci_low": value, "ci_high": value, "n": 10}

    return {
        "metrics": {
            "hard_violation_rate": block(hard),
            "soft_violation_rate": block(0.4),
            "fact_recall": block(recall),
            "error_rate": block(error),
            "grammar_error_delta": block(0.0),
        }
    }


def test_gate_passes_at_baseline_and_fails_a_hard_violation_rise() -> None:
    config = load_config(ROOT / "configs" / "smoke.yaml")
    baseline = _summary(0.10, 0.99)
    assert gate.evaluate(_summary(0.10, 0.99), config, baseline=baseline)["passed"]
    worse = gate.evaluate(_summary(0.15, 0.99), config, baseline=baseline)
    assert not worse["passed"]
    assert "hard_violation_rate" in worse["failed"]
    assert "hard_violation_rate_change" in worse["failed"]


def test_gate_fails_a_fact_recall_regression() -> None:
    config = load_config(ROOT / "configs" / "smoke.yaml")
    baseline = _summary(0.10, 0.99)
    report = gate.evaluate(_summary(0.10, 0.90), config, baseline=baseline)
    assert not report["passed"]
    assert "fact_recall_change" in report["failed"]


def test_compare_pairs_rows_and_reports_zero_for_identical_runs() -> None:
    rows = {
        "a": {
            "id": "a",
            "source_type": "ai",
            "domain": "business",
            "length_bucket": "short",
            "split": "dev",
            "word_count": 10,
            "status": "ok",
            "latency_ms": 100.0,
            "detectors": {"internal_proxy": {"passed": True, "score": 10.0}},
            "meaning": {"hard": 0, "soft": 0, "fact_recall": 1.0, "fact_precision": 1.0},
            "fluency": {"grammar_error_delta": 0, "readability_delta": 0.0, "perplexity_delta": 0.0},
            "change": {"identical": False, "changed_share": 0.2, "sentence_changed_rate": 1.0},
            "changed_coverage": {"eligible": 1, "changed": 1, "rate": 1.0, "passed": True},
            "fallback": False,
            "repair": False,
            "tokens": {"total": 100, "tracked": True},
            "cost_usd": None,
        }
    }
    report = compare.compare(rows, rows, iterations=100)
    assert report["n"] == 1
    hard = next(item for item in report["metrics"] if item["key"] == "hard_violation")
    assert hard["delta"] == 0.0


def test_counts_uses_recorded_word_counts() -> None:
    summary = counts(
        [
            {"source_type": "ai", "domain": "x", "length_bucket": "short", "split": "dev", "word_count": 12, "text": "ignored"},
            {"source_type": "human", "domain": "x", "length_bucket": "long", "split": "dev", "word_count": 30, "text": "ignored"},
        ]
    )
    assert summary["words"] == 42
    assert summary["by_source_type"] == {"ai": 1, "human": 1}


def test_full_run_writes_reports_without_a_provider(tmp_path: Path) -> None:
    rows = [
        {
            "id": "test-ai-1",
            "text": (
                "In today's fast-paced world, teams leverage robust tools to streamline "
                "workflows. Furthermore, this approach fosters collaboration."
            ),
            "source_type": "ai",
            "source_model": "unknown",
            "domain": "business",
            "length_bucket": "short",
            "split": "dev",
            "notes": "synthetic test row",
            "version": "test",
        },
        {
            "id": "test-human-1",
            "text": "Ana opened the notebook on the train and wrote the date at the top.",
            "source_type": "human",
            "source_model": None,
            "domain": "general",
            "length_bucket": "short",
            "split": "dev",
            "notes": "synthetic test row",
            "version": "test",
        },
    ]
    dataset = tmp_path / "prompts.jsonl"
    dataset.write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8"
    )

    config = json.loads(json.dumps(DEFAULTS))
    config["dataset"] = str(dataset)
    config["run"]["split"] = "dev"
    config["run"]["progress_every"] = 0
    config["run"]["label"] = "test-run"
    config["provider"]["mode"] = "local"
    config["metrics"]["bootstrap"]["iterations"] = 100

    out = tmp_path / "run"
    summary = run_eval(config, out)

    assert summary["counts"]["total"] == 2
    assert summary["meta"]["label"] == "test-run"
    assert summary["meta"]["provider_mode"] == "local"
    assert summary["meta"]["git_sha"]
    assert summary["meta"]["config_sha256"]
    assert (out / "report.md").is_file()
    assert (out / "summary.json").is_file()
    results = [json.loads(line) for line in (out / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [row["id"] for row in results] == ["test-ai-1", "test-human-1"]
    assert all(row["status"] == "ok" for row in results)
    assert summary["metrics"]["error_rate"]["value"] == 0.0


def test_smoke_reference_matches_the_current_gate_shape() -> None:
    reference = json.loads(
        (ROOT / "eval" / "data" / "smoke_baseline.json").read_text(encoding="utf-8")
    )
    for key in ("hard_violation_rate", "fact_recall", "error_rate"):
        assert key in reference["metrics"]
    assert reference["meta"]["rows"] == 20
