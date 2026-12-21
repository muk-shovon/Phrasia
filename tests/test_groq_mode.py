"""Groq mode: mocked urllib transport only, rule-engine fallback."""
from __future__ import annotations

import io
import json
import re
import time
import urllib.error
import urllib.request
from typing import Any

import pytest

from backend.core import ai, groq, humanizer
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
            key = source
            answer = chat_map.get(source)
            spans: list = []
            if answer is None:
                # Paragraphs arrive masked; match against masked map keys
                # and return the answer with the same placeholders copied.
                for candidate_key in chat_map:
                    masked_key, candidate_spans = ai._mask_paragraph(candidate_key)
                    if masked_key == source:
                        key = candidate_key
                        spans = candidate_spans
                        answer = chat_map[key]
                        break
            if isinstance(answer, list):
                answer = answer[min(1 if retry else 0, len(answer) - 1)]
            if answer is None:
                raise AssertionError(f"unexpected paragraph: {source!r}")
            for span in spans:
                answer = answer.replace(span.original, span.placeholder, 1)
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
    assert result["meta"]["groq_models"] == ["openai/gpt-oss-120b"]
    assert result["meta"]["purpose"] == "general"
    assert result["meta"]["register"] == "conversational"
    assert result["meta"]["strength"] == "standard"
    assert "sent to Groq" in result["meta"]["ai_note"]
    assert PARA_A_AI in result["text"]
    assert PARA_B_AI in result["text"]


def test_groq_retry_once_then_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    bad = "Library loans fell by 44% in one survey of first-year students in 2024."
    calls = _install_fake(monkeypatch, {PARA_A: PARA_A_AI, PARA_B: [bad, bad, bad, bad]})
    # The local fallback for PARA_B is only a cosmetic synonym swap, so the
    # final changed-coverage gate rejects the whole result instead of
    # returning a partially changed fake success.
    with pytest.raises(ValueError, match="could not produce a valid changed result"):
        humanizer.humanize(f"{PARA_A}\n\n{PARA_B}")
    assert len(calls) == 4  # batch + two repair rounds + final coverage regeneration


def test_groq_em_dash_never_survives_into_displayed_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answer = "In one 2024 survey, library loans for first-year students fell \u2014 by 18%."
    _install_fake(monkeypatch, {PARA_B: answer})
    result = humanizer.humanize(PARA_B)
    assert result["meta"]["ai_mode"] == "groq"
    assert "\u2014" not in result["text"] and "\u2013" not in result["text"]
    assert "\u2014" not in result["audit"].get("final", "")
    for sentence in result["sentences"]:
        assert "\u2014" not in str(sentence.get("text", ""))


def test_groq_retry_can_succeed(monkeypatch: pytest.MonkeyPatch) -> None:
    bad = "Library loans fell by 44% in one survey of first-year students in 2024."
    _install_fake(monkeypatch, {PARA_B: [bad, PARA_B_AI]})
    result = humanizer.humanize(PARA_B)
    assert result["meta"]["ai_mode"] == "groq"
    assert PARA_B_AI in result["text"]


def test_groq_limit_hit_returns_controlled_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake(monkeypatch, {}, limit_hit=True)
    # Rate-limited Groq + cosmetic-only local fallback cannot pass the final
    # changed-coverage gate, so the API surfaces a controlled retry error
    # instead of a fake success with unchanged prose. The message names the
    # real cause (the provider limit) instead of blaming the rewrite checks.
    with pytest.raises(ValueError, match="Groq could not finish this text") as exc:
        humanizer.humanize(PARA_B)
    assert "rate limit" in str(exc.value)


def test_partial_daily_cap_interruption_names_the_cause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cap hit after some paragraphs succeeded must still explain the 422."""
    from backend.core import ai as ai_engine

    def fake_rewrite(text, **kwargs):
        first = text.split("\n\n")[0]
        return (
            f"{first}\n\n{text.split(chr(10) + chr(10))[1]}",
            1,
            [2],
            ["the free-plan daily limit was reached. Try again in 900 seconds."],
        )

    monkeypatch.setattr(ai_engine, "rewrite_document", fake_rewrite)
    monkeypatch.setattr(groq, "configured", lambda: True)
    with pytest.raises(ValueError, match="Groq could not finish this text") as exc:
        humanizer.humanize(f"{PARA_A}\n\n{PARA_B}")
    assert "daily limit" in str(exc.value)


def test_daily_request_cap_blocks_the_model_and_fails_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "1")
    groq._BLOCKED.clear()
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()
    slept: list[float] = []
    monkeypatch.setattr(groq.time, "sleep", lambda seconds: slept.append(seconds))
    seen: list[str] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float = 60.0):
        payload = json.loads((request.data or b"{}").decode("utf-8"))
        seen.append(payload["model"])
        raise urllib.error.HTTPError(
            request.full_url, 429, "Too Many Requests",
            {
                "retry-after": "865",
                "x-ratelimit-remaining-requests": "0",
                "x-ratelimit-reset-requests": "24h0m0s",
            },
            io.BytesIO(b"{}"),
        )

    monkeypatch.setattr(groq, "_urlopen", fake_urlopen)
    with pytest.raises(ai.AiRewriteFailed, match="daily limit"):
        groq.chat("Rewrite this.", PARA_B)
    assert slept == []
    assert seen == ["openai/gpt-oss-120b"]  # the second attempt is skipped
    # The next request must not spend another provider request at all.
    with pytest.raises(ai.AiRewriteFailed, match="daily limit"):
        groq.chat("Rewrite this.", PARA_B)
    assert seen == ["openai/gpt-oss-120b"]
    groq._BLOCKED.clear()


def test_no_key_never_calls_groq(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    def boom(*args: object, **kwargs: object):
        raise AssertionError("Groq must not be called without a key")

    monkeypatch.setattr(groq, "_urlopen", boom)
    result = humanizer.humanize(PARA_B)
    # Auto picks the in-process ML engine when its trained model is available,
    # otherwise the rule engine; either way Groq is never called without a key.
    assert result["meta"]["ai_mode"] in {"ml", "rule"}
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


def test_full_primary_bucket_uses_a_ready_model_without_sleeping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A full primary window must not stall a request another model can take."""
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "1")
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()
    groq._record_usage(7900, model="openai/gpt-oss-120b")
    slept: list[float] = []
    monkeypatch.setattr(groq.time, "sleep", lambda seconds: slept.append(seconds))
    seen: list[str] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float = 60.0):
        payload = json.loads((request.data or b"{}").decode("utf-8"))
        seen.append(payload["model"])
        return _FakeResponse(
            json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")
        )

    monkeypatch.setattr(groq, "_urlopen", fake_urlopen)
    assert groq.chat("Rewrite this.", PARA_B) == "ok"
    assert slept == []
    assert seen == ["qwen/qwen3.8-27b"]
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()


def test_long_pacing_estimate_probes_the_api_instead_of_sleeping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stale header/local estimate must not cost the user a long stall."""
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "1")
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()
    groq._note_headers(
        "openai/gpt-oss-120b",
        {"x-ratelimit-remaining-tokens": "0", "x-ratelimit-reset-tokens": "865s"},
    )
    assert groq._wait_seconds(1000, model="openai/gpt-oss-120b") > 300
    slept: list[float] = []
    monkeypatch.setattr(groq.time, "sleep", lambda seconds: slept.append(seconds))
    seen: list[str] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float = 60.0):
        payload = json.loads((request.data or b"{}").decode("utf-8"))
        seen.append(payload["model"])
        return _FakeResponse(
            json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")
        )

    monkeypatch.setattr(groq, "_urlopen", fake_urlopen)
    assert groq.chat("Rewrite this.", PARA_B) == "ok"
    assert slept == []
    assert seen == ["openai/gpt-oss-120b"]
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()


def test_fresh_short_token_window_is_waited_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The provider's own short token window is accurate, so sleep it out."""
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "1")
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()
    groq._note_headers(
        "openai/gpt-oss-120b",
        {"x-ratelimit-remaining-tokens": "10", "x-ratelimit-reset-tokens": "2s"},
    )
    slept: list[float] = []
    monkeypatch.setattr(groq.time, "sleep", lambda seconds: slept.append(seconds))
    seen: list[str] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float = 60.0):
        payload = json.loads((request.data or b"{}").decode("utf-8"))
        seen.append(payload["model"])
        return _FakeResponse(
            json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")
        )

    monkeypatch.setattr(groq, "_urlopen", fake_urlopen)
    assert groq.chat("Rewrite this.", PARA_B) == "ok"
    assert len(slept) == 1 and 1.0 <= slept[0] <= 2.1
    assert seen == ["openai/gpt-oss-120b"]
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()


def test_payload_keeps_the_model_defaults_for_reasoning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """gpt-oss echoes the source when its reasoning is forced to the minimum."""
    calls = _install_fake(monkeypatch, {PARA_B: PARA_B_AI})
    groq.chat("Rewrite this.", PARA_B)
    assert "reasoning_effort" not in calls[0]
    assert "max_tokens" not in calls[0]


def test_pacing_waits_only_when_the_minute_budget_is_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "1")
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()
    assert groq._wait_seconds(1000) == 0.0
    groq._record_usage(7900)
    assert groq._wait_seconds(1000) > 0.0
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()


def test_model_a_pacing_does_not_consume_model_b_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rate-limit state is per model: a full bucket on A never delays B."""
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "1")
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()
    groq._record_usage(7900, model="openai/gpt-oss-120b")
    assert groq._wait_seconds(1000, model="openai/gpt-oss-120b") > 0.0
    assert groq._wait_seconds(1000, model="qwen/qwen3.8-27b") == 0.0
    assert groq._wait_seconds(1000, model="openai/gpt-oss-20b") == 0.0
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()


def test_header_snapshot_drives_the_wait_when_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "1")
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()
    groq._note_headers(
        "openai/gpt-oss-120b",
        {"x-ratelimit-remaining-tokens": "10", "x-ratelimit-reset-tokens": "4.5s"},
    )
    # Provider says almost nothing is left: wait for its reset, not the guess.
    assert 4.0 <= groq._wait_seconds(500, model="openai/gpt-oss-120b") <= 4.5
    # Other models are unaffected by that snapshot.
    assert groq._wait_seconds(500, model="qwen/qwen3.8-27b") == 0.0
    # A stale snapshot (reset already passed) falls back to the local estimate.
    groq._HEADER_STATE["openai/gpt-oss-120b"] = (
        10,
        time.monotonic() - 1,
    )
    assert groq._wait_seconds(500, model="openai/gpt-oss-120b") == 0.0
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()


def test_local_estimate_is_used_when_headers_are_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "1")
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()
    groq._record_usage(7900, model="openai/gpt-oss-120b")
    # No headers for this model: the local window still protects the budget.
    assert groq._wait_seconds(1000, model="openai/gpt-oss-120b") > 0.0
    groq._WINDOWS.clear()
    groq._HEADER_STATE.clear()


def test_output_estimate_scales_with_source_size() -> None:
    short = groq._output_estimate("Hello there.")
    long_text = "word " * 4000
    assert short == 600  # floor for small inputs
    assert groq._output_estimate(long_text) > short
    assert groq._output_estimate(long_text) <= 4000  # capped, not unbounded
    # It must beat a fixed +600 for a large batch.
    assert groq._output_estimate(long_text) > 600


def test_retry_after_header_is_parsed_with_a_safe_maximum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert groq._retry_after_seconds({"retry-after": "3"}) == 3.0
    assert groq._retry_after_seconds({"Retry-After": "2.5"}) == 2.5
    assert groq._retry_after_seconds({"retry-after": "7.66s"}) == 7.66
    assert groq._retry_after_seconds({"x-ratelimit-reset-tokens": "2m59.56s"}) == 179.56
    assert groq._retry_after_seconds({}) is None
    assert groq._retry_after_seconds({"retry-after": "soon"}) is None


def test_retry_after_longer_than_the_maximum_keeps_the_free_plan_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "0")
    slept: list[float] = []
    monkeypatch.setattr(groq.time, "sleep", lambda seconds: slept.append(seconds))
    seen: list[str] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float = 60.0):
        payload = json.loads((request.data or b"{}").decode("utf-8"))
        seen.append(payload["model"])
        # A wait longer than _MAX_WAIT on the last model: do not sleep it.
        raise urllib.error.HTTPError(
            request.full_url, 429, "Too Many Requests",
            {"retry-after": "9999"}, io.BytesIO(b"{}"),
        )

    monkeypatch.setattr(groq, "_urlopen", fake_urlopen)
    with pytest.raises(ai.AiRewriteFailed) as excinfo:
        groq.chat("Rewrite this.", PARA_B)
    message = str(excinfo.value)
    assert "free-plan rate limit was reached" in message
    assert "Try again in" in message
    assert slept == []  # never blocked on an unreasonably long wait
    # Bounded: one chain plus the single extra try, nothing more.
    assert len(seen) <= len(groq.model_chain()) + 1


def test_api_key_never_leaks_into_errors_or_logs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    key = "test-key-should-never-appear"
    monkeypatch.setenv("GROQ_API_KEY", key)
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "0")
    import logging

    def fail_429(request: urllib.request.Request, timeout: float = 60.0):
        raise urllib.error.HTTPError(
            request.full_url, 429, "Too Many Requests",
            {"retry-after": "1"}, io.BytesIO(b"{}"),
        )

    monkeypatch.setattr(groq, "_urlopen", fail_429)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ai.AiRewriteFailed) as excinfo:
            groq.chat("Rewrite this.", PARA_B)
    assert key not in str(excinfo.value)
    assert key not in caplog.text
    # The failed request itself carried the key, but never into text.
    assert key not in json.dumps(
        [record.getMessage() for record in caplog.records]
    )


def test_concurrent_model_attribution_stays_per_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "0")
    import threading

    results: dict[str, list[str]] = {}
    barrier = threading.Barrier(2)

    def worker(label: str, model: str) -> None:
        groq.reset_call_models()
        barrier.wait()  # both jobs record at the same time

        def fake_urlopen(request: urllib.request.Request, timeout: float = 60.0):
            payload = json.loads((request.data or b"{}").decode("utf-8"))
            assert payload["model"] == model
            return _FakeResponse(
                json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")
            )

        # Each thread calls through the same module-level _urlopen slot;
        # pin per call so the assertion inside stays thread-correct.
        with monkeypatch.context() as context:
            context.setattr(groq, "_urlopen", fake_urlopen)
            groq.chat("Rewrite this.", PARA_B, model=model)
        results[label] = groq.last_models()

    threads = [
        threading.Thread(target=worker, args=("a", "openai/gpt-oss-120b")),
        threading.Thread(target=worker, args=("b", "qwen/qwen3.8-27b")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results["a"] == ["openai/gpt-oss-120b"]
    assert results["b"] == ["qwen/qwen3.8-27b"]


def test_model_chain_is_pinned_by_groq_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-20b")
    assert groq.model_chain() == ["openai/gpt-oss-20b"]
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    assert groq.model_chain()[0] == "openai/gpt-oss-120b"
    assert len(groq.model_chain()) > 1


def test_model_attribution_is_per_call_not_one_global_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setenv("PHRASIA_GROQ_PACE", "0")
    groq.reset_call_models()
    seen: list[str] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float = 60.0):
        payload = json.loads((request.data or b"{}").decode("utf-8"))
        seen.append(payload["model"])
        # Call 2's first attempt (2nd request overall) hits 429 on the
        # default model, so that call is answered by the fallback model.
        if len(seen) == 2:
            raise urllib.error.HTTPError(
                request.full_url, 429, "Too Many Requests", {}, io.BytesIO(b"{}")
            )
        return _FakeResponse(
            json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")
        )

    monkeypatch.setattr(groq, "_urlopen", fake_urlopen)
    assert groq.chat("Rewrite this.", PARA_B) == "ok"
    assert groq.chat("Rewrite this.", PARA_B) == "ok"
    assert seen == [
        "openai/gpt-oss-120b",
        "openai/gpt-oss-120b",
        "qwen/qwen3.8-27b",
    ]
    assert groq.last_models() == ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]
    assert groq.last_model() == "qwen/qwen3.8-27b"
    groq.reset_call_models()
    assert groq.last_models() == []


def test_candidate_validation_used_by_the_ai_path() -> None:
    assert validate_candidate(PARA_B, PARA_B_AI)
    assert not validate_candidate(PARA_B, PARA_B.replace("18%", "9%"))
