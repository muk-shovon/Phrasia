"""Offline local ML provider, engine selector and safe endpoint handling."""
from __future__ import annotations

import io
import json

import pytest

from backend.core import humanizer, local_llm

PARA_B = "Library loans fell by 18% in one survey of first-year students in 2024."
PARA_B_AI = "In one 2024 survey, library loans for first-year students fell by 18%."


class _FakeResponse(io.BytesIO):
    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def test_validate_url_allows_local_and_private_hosts_only(monkeypatch) -> None:
    assert local_llm.validate_url("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434/v1"
    assert local_llm.validate_url("http://localhost:1234/v1/") == "http://localhost:1234/v1"
    assert local_llm.validate_url("http://192.168.1.20:11434/v1") == "http://192.168.1.20:11434/v1"
    assert local_llm.validate_url("https://example.com/v1") == local_llm.DEFAULT_URL
    assert local_llm.validate_url("file:///etc/passwd") == local_llm.DEFAULT_URL
    assert local_llm.validate_url("http://user:pass@127.0.0.1:11434/v1") == local_llm.DEFAULT_URL
    monkeypatch.setenv("PHRASIA_OFFLINE_ML_ALLOW_ANY_HOST", "1")
    assert local_llm.validate_url("https://gpu.localnet.example/v1") == "https://gpu.localnet.example/v1"


def test_chat_strips_thinking_and_records_usage(monkeypatch) -> None:
    open_tag = "<" + "think" + ">"
    close_tag = "</" + "think" + ">"
    payload = {
        "choices": [{"message": {"content": f"{open_tag}secret plan{close_tag}{PARA_B_AI}"}}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19},
    }

    def fake_urlopen(request, timeout=60.0):
        return _FakeResponse(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr(local_llm, "_urlopen", fake_urlopen)
    local_llm.reset_usage()
    with local_llm.using_config("http://127.0.0.1:11434/v1", "test-model", True):
        assert local_llm.configured()
        assert local_llm.chat("system", PARA_B) == PARA_B_AI
        stats = local_llm.usage()
    assert stats["calls"] == 1
    assert stats["total_tokens"] == 19
    assert stats["models"] == ["test-model"]


def test_humanizer_uses_offline_ml_when_selected(monkeypatch) -> None:
    with local_llm.using_config("http://127.0.0.1:11434/v1", "test-local-model", True):
        monkeypatch.setattr(
            local_llm, "chat", lambda system, user, **kwargs: PARA_B_AI
        )
        result = humanizer.humanize(PARA_B, engine_mode="offline")
    meta = result["meta"]
    assert meta["ai_mode"] == "offline_ml"
    assert meta["engine_mode"] == "offline"
    assert meta["offline_model"] == "test-local-model"
    assert "Offline ML" in meta["ai_note"]
    assert result["text"] == PARA_B_AI


def test_humanizer_rule_mode_ignores_configured_keys(monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    with local_llm.using_config("http://127.0.0.1:11434/v1", "test-local-model", True):
        result = humanizer.humanize(PARA_B, engine_mode="rule")
    assert result["meta"]["ai_mode"] == "rule"
    assert result["meta"]["engine_mode"] == "rule"


def test_settings_roundtrip_engine_and_offline_fields(client) -> None:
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
    assert body["engine_mode"] == "offline"
    assert body["offline_ml_enabled"] is True
    assert body["offline_ml_url"] == "http://127.0.0.1:11434/v1"
    assert body["offline_ml_model"] == "qwen2.5:3b"
    # Unsafe/unknown values are normalized or rejected on save.
    bad = client.put(
        "/api/settings",
        json={"engine_mode": "bogus", "offline_ml_url": "http://example.com/v1"},
    )
    assert bad.status_code == 200, bad.text
    assert bad.json()["engine_mode"] == "auto"
    assert bad.json()["offline_ml_url"] == "http://127.0.0.1:11434/v1"
