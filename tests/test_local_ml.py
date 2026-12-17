"""In-process Python-trained ML engine, selector and settings."""
from __future__ import annotations

import json

import pytest

from backend.core import humanizer
from backend.engine import humanize as engine
from backend.engine import ml

PARA_B = "Library loans fell by 18% in one survey of first-year students in 2024."
TEXT = "It is important to note that libraries play a pivotal role in student success."


def test_trained_model_loads_with_holdout_metrics() -> None:
    info = ml.info()
    assert info["configured"] is True
    assert info["working"] is True
    assert info["state"] == "working"
    assert info["model"]
    assert info["metrics"]["accuracy"] > 0.6
    assert info["metrics"]["auroc"] > 0.6
    assert info["metrics"]["train_examples"] > 0
    assert info["corpus"]["books"] >= 12


def test_score_delta_prefers_natural_candidate_over_patterned_source() -> None:
    patterned = (
        "This approach facilitates seamless collaboration and enhances overall "
        "productivity across diverse teams."
    )
    natural = (
        "This approach facilitates smooth collaboration and enhances overall "
        "productivity across diverse teams."
    )
    assert ml.score_delta(patterned, natural) > 0
    assert ml.score_delta(patterned, patterned) == 0
    assert ml.naturalness(patterned, natural) > ml.naturalness(patterned, patterned)


def test_humanizer_ml_mode_uses_in_process_model_without_endpoint_meta() -> None:
    ml.reset_usage()
    result = humanizer.humanize(TEXT, engine_mode="ml")
    meta = result["meta"]
    assert meta["ai_mode"] == "ml"
    assert meta["engine_mode"] == "ml"
    assert meta["engine_model"] == ml.info()["model"]
    assert "offline_model" not in meta and "offline_models" not in meta
    assert meta["ai_stats"]["candidates_scored"] >= 1
    assert meta["ai_stats"]["documents"] == 1
    assert meta["ai_stats"]["attempted"] is True
    assert "not a generative LLM" in meta["ai_note"]
    assert "No text left this machine" in meta["ai_note"]
    # Legacy "offline" is normalized to the in-process ML mode.
    legacy = humanizer.humanize(TEXT, engine_mode="offline")
    assert legacy["meta"]["engine_mode"] == "ml"
    assert legacy["meta"]["ai_mode"] == "ml"


def test_humanizer_ml_mode_does_not_raise_false_changed_result_error() -> None:
    # A plain factual sentence may have no safe rewrite candidate; ML mode
    # returns the checked result honestly instead of failing the Groq-only
    # changed-coverage gate.
    result = humanizer.humanize(PARA_B, engine_mode="ml")
    assert result["meta"]["ai_mode"] == "ml"
    assert result["text"]


def test_ml_candidate_scores_can_change_the_selected_rule_candidate(monkeypatch) -> None:
    sample = (
        "In today's fast-paced world, it is crucial to delve into the comprehensive "
        "framework that leverages robust methodologies."
    )
    monkeypatch.setattr(ml, "available", lambda: True)
    monkeypatch.setattr(
        ml,
        "score_delta",
        lambda source, candidate: 20.0 if "it's crucial" in candidate else 0.0,
    )
    ml.reset_usage()
    result = engine.rewrite(sample, tone="casual", strength="medium", use_ml=True)
    usage = ml.usage()
    assert usage["candidates_scored"] > 0
    assert usage["candidates_changed"] >= 1
    assert "it's crucial" in result["text"]


def test_selector_auto_ml_rule_and_missing_model(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    auto = humanizer.humanize(PARA_B, engine_mode="auto")
    assert auto["meta"]["engine_mode"] == "auto"
    if ml.available():
        assert auto["meta"]["ai_mode"] == "ml"
        assert "Groq API key" in auto["meta"]["ai_note"]
    else:
        assert auto["meta"]["ai_mode"] == "rule"

    rule = humanizer.humanize(PARA_B, engine_mode="rule")
    assert rule["meta"]["ai_mode"] == "rule"
    assert rule["meta"]["engine_mode"] == "rule"
    assert "offline_model" not in rule["meta"]

    api = humanizer.humanize(PARA_B, engine_mode="api")
    assert api["meta"]["ai_mode"] == "rule"
    assert "Groq API key" in api["meta"]["ai_note"]

    monkeypatch.setenv("PHRASIA_ML_MODEL", str(tmp_path / "missing-model.json.gz"))
    ml.reload()
    missing = humanizer.humanize(PARA_B, engine_mode="ml")
    assert missing["meta"]["engine_mode"] == "ml"
    assert missing["meta"]["ai_mode"] == "rule"
    assert "not trained or installed" in missing["meta"]["ai_note"]


def test_rule_mode_never_calls_external_providers(monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")

    def boom(*args: object, **kwargs: object):
        raise AssertionError("external provider must not be called in rule mode")

    monkeypatch.setattr("backend.core.groq._urlopen", boom)
    ml.reset_usage()
    result = humanizer.humanize(TEXT, engine_mode="rule")
    assert result["meta"]["ai_mode"] == "rule"
    assert result["meta"]["engine_mode"] == "rule"
    assert ml.usage()["candidates_scored"] == 0


def test_settings_ml_mode_legacy_normalization_and_status(client) -> None:
    response = client.put(
        "/api/settings",
        json={
            "engine_mode": "offline",
            "offline_ml_enabled": True,
            "offline_ml_url": "http://127.0.0.1:11434/v1",
            "offline_ml_model": "qwen2.5:3b",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["engine_mode"] == "ml"
    for removed in ("offline_ml_enabled", "offline_ml_url", "offline_ml_model"):
        assert removed not in body

    bad = client.put("/api/settings", json={"engine_mode": "bogus"})
    assert bad.status_code == 200, bad.text
    assert bad.json()["engine_mode"] == "auto"

    status = client.get("/api/settings/ai-status")
    assert status.status_code == 200, status.text
    status_body = status.json()
    assert "offline_ml" not in status_body
    assert status_body["ml"]["model"] == ml.info()["model"]
    assert status_body["ml"]["working"] is True

    from backend.api.routes_settings import SETTINGS_PATH

    settings = client.get("/api/settings").json()
    assert settings["engine_mode"] == "auto"
    on_disk = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    assert not any(key.startswith("offline_ml") for key in on_disk)
