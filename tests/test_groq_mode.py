"""Groq mode: mocked urllib transport only, rule-engine fallback."""
from __future__ import annotations

import io
import json
import re
import urllib.error
import urllib.request
from typing import Any

import pytest

from backend.core import groq, humanizer
from backend.core.ai import validate_candidate
from backend.engine import humanize as engine

PARA_A = "The nurse starts at 8:30 and the handover takes 20 minutes for 12 nurses in March."
PARA_A_AI = "At 8:30 the nurse starts, and handover takes 20 minutes for 12 nurses in March."
PARA_B = "Library loans fell by 18% in one survey of first-year students in 2024."
PARA_B_AI = "In one 2024 survey, library loans for first-year students fell by 18%."


class _FakeResponse(io.BytesIO):
    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def _install_fake(
    monkeypatch: pytest.MonkeyPatch,
    chat_map: dict[str, Any],
    *,
    limit_hit: bool = False,
) -> list[dict[str, Any]]:
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "0")
    calls: list[dict[str, Any]] = []
    requests: list[urllib.request.Request] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float = 60.0):
        requests.append(request)
        if limit_hit:
            raise urllib.error.HTTPError(
                request.full_url, 429, "Too Many Requests", {}, io.BytesIO(b"{}")
            )
        payload = json.loads((request.data or b"{}").decode("utf-8"))
        calls.append(payload)
        system = payload["messages"][0]["content"]
        user = payload["messages"][1]["content"]
        retry = (
            "Rewrite each paragraph below from scratch" in user
            or "previous rewrite" in system
        )

        def resolve(source: str) -> str:
            answer = chat_map.get(source)
            if isinstance(answer, list):
                answer = answer[min(1 if retry else 0, len(answer) - 1)]
            if answer is None:
                raise AssertionError(f"unexpected paragraph: {source!r}")
            return answer

        tagged = re.findall(r"<p>(.*?)</p>", user, re.S)
        if tagged:
            content = "\n\n".join(
                f"<p>{resolve(source.strip())}</p>" for source in tagged
            )
        else:
            content = resolve(user)
        return _FakeResponse(
            json.dumps({"choices": [{"message": {"content": content}}]}).encode("utf-8")
        )

    monkeypatch.setattr(groq, "_urlopen", fake_urlopen)
    _install_fake.requests = requests  # type: ignore[attr-defined]
    return calls


def test_groq_chat_uses_env_key_and_default_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _install_fake(monkeypatch, {PARA_B: PARA_B_AI})
    assert groq.chat("Rewrite this.", PARA_B) == PARA_B_AI
    assert calls[0]["model"] == "openai/gpt-oss-120b"
    request = _install_fake.requests[0]  # type: ignore[attr-defined]
    assert request.headers.get("Authorization") == "Bearer test-key-not-real"
    assert request.get_header("User-agent") == "Phrasia/0.2.0"
    assert calls[0]["messages"][0]["content"] == "Rewrite this."
    assert calls[0]["messages"][1]["content"] == PARA_B


def test_groq_model_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-20b")
    assert groq.model_name() == "openai/gpt-oss-20b"
    monkeypatch.setenv("GROQ_MODEL", "bad model")
    assert groq.model_name() == "openai/gpt-oss-120b"


def test_groq_mode_rewrites_and_discloses(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake(monkeypatch, {PARA_A: PARA_A_AI, PARA_B: PARA_B_AI})
    result = humanizer.humanize(f"{PARA_A}\n\n{PARA_B}")
    assert result["meta"]["ai_mode"] == "groq"
    assert result["meta"]["groq_model"] == "openai/gpt-oss-120b"
    assert "sent to Groq" in result["meta"]["ai_note"]
    assert PARA_A_AI in result["text"]
    assert PARA_B_AI in result["text"]


def test_groq_retry_once_then_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    bad = "Library loans fell by 44% in one survey of first-year students in 2024."
    calls = _install_fake(monkeypatch, {PARA_A: PARA_A_AI, PARA_B: [bad, bad, bad, bad]})
    result = humanizer.humanize(f"{PARA_A}\n\n{PARA_B}")
    expected = engine.rewrite(PARA_B, tone="casual", strength="medium", variation=0)["text"]
    assert PARA_A_AI in result["text"]
    assert expected in result["text"]
    assert "keep every number exactly" in result["meta"]["ai_note"]
    assert len(calls) == 3  # one batched call, two repair rounds for PARA_B


def test_groq_retry_can_succeed(monkeypatch: pytest.MonkeyPatch) -> None:
    bad = "Library loans fell by 44% in one survey of first-year students in 2024."
    _install_fake(monkeypatch, {PARA_B: [bad, PARA_B_AI]})
    result = humanizer.humanize(PARA_B)
    assert result["meta"]["ai_mode"] == "groq"
    assert PARA_B_AI in result["text"]


def test_groq_limit_hit_falls_back_without_raising(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake(monkeypatch, {}, limit_hit=True)
    result = humanizer.humanize(PARA_B)
    expected = engine.rewrite(PARA_B, tone="casual", strength="medium", variation=0)["text"]
    assert result["text"] == expected
    assert result["meta"]["ai_mode"] == "rule"
    assert "Groq" in result["meta"]["ai_note"]
    assert "rate limit" in result["meta"]["ai_note"]
    assert "rule engine" in result["meta"]["ai_note"]


def test_no_key_never_calls_groq(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    def boom(*args: object, **kwargs: object):
        raise AssertionError("Groq must not be called without a key")

    monkeypatch.setattr(groq, "_urlopen", boom)
    result = humanizer.humanize(PARA_B)
    assert result["meta"]["ai_mode"] == "rule"
    assert "Groq API key" in result["meta"]["ai_note"]


def test_429_switches_to_the_next_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "0")
    seen: list[str] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float = 60.0):
        payload = json.loads((request.data or b"{}").decode("utf-8"))
        seen.append(payload["model"])
        if len(seen) == 1:
            raise urllib.error.HTTPError(
                request.full_url, 429, "Too Many Requests", {}, io.BytesIO(b"{}")
            )
        return _FakeResponse(
            json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")
        )

    monkeypatch.setattr(groq, "_urlopen", fake_urlopen)
    assert groq.chat("Rewrite this.", PARA_B) == "ok"
    assert seen == ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]


def test_429_waits_before_the_final_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "0")
    slept: list[float] = []
    monkeypatch.setattr(groq.time, "sleep", lambda seconds: slept.append(seconds))
    seen: list[str] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float = 60.0):
        payload = json.loads((request.data or b"{}").decode("utf-8"))
        seen.append(payload["model"])
        if len(seen) <= 3:
            raise urllib.error.HTTPError(
                request.full_url, 429, "Too Many Requests",
                {"retry-after": "3"}, io.BytesIO(b"{}"),
            )
        return _FakeResponse(
            json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")
        )

    monkeypatch.setattr(groq, "_urlopen", fake_urlopen)
    assert groq.chat("Rewrite this.", PARA_B) == "ok"
    assert slept == [3.0]
    assert seen[-1] == "openai/gpt-oss-120b"


def test_pacing_waits_only_when_the_minute_budget_is_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "1")
    groq._WINDOW.clear()
    assert groq._wait_seconds(1000) == 0.0
    groq._record_usage(7900)
    assert groq._wait_seconds(1000) > 0.0
    groq._WINDOW.clear()


def test_model_chain_is_pinned_by_groq_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-20b")
    assert groq.model_chain() == ["openai/gpt-oss-20b"]
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    assert groq.model_chain()[0] == "openai/gpt-oss-120b"
    assert len(groq.model_chain()) > 1


def test_candidate_validation_used_by_the_ai_path() -> None:
    assert validate_candidate(PARA_B, PARA_B_AI)
    assert not validate_candidate(PARA_B, PARA_B.replace("18%", "9%"))
