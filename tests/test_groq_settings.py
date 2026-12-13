"""User-entered Groq key: write-only storage, env override, delete."""
from __future__ import annotations

import pytest

from backend.api.routes_settings import load_settings, save_settings
from backend.core import groq

FAKE_KEY = "test-key-not-real"


def test_saved_key_is_write_only_and_env_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert load_settings()["groq_key_set"] is False
    assert groq.api_key() == ""

    returned = save_settings({"groq_api_key": FAKE_KEY})
    assert "groq_api_key" not in returned
    assert returned["groq_key_set"] is True
    assert groq.api_key() == FAKE_KEY
    assert groq.configured() is True

    monkeypatch.setenv("GROQ_API_KEY", "env-fake-key")
    assert groq.api_key() == "env-fake-key"


def test_saved_key_can_be_deleted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    save_settings({"groq_api_key": FAKE_KEY})
    assert groq.api_key() == FAKE_KEY

    save_settings({"groq_api_key": ""})
    assert load_settings()["groq_key_set"] is False
    assert groq.api_key() == ""
    assert groq.configured() is False


def test_ai_status_reports_not_configured_without_key(client, monkeypatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    response = client.get("/api/settings/ai-status")
    assert response.status_code == 200
    body = response.json()["groq"]
    assert body["configured"] is False
    assert body["working"] is False
    assert body["state"] == "not_configured"


def test_ai_status_green_when_models_endpoint_ok(client, monkeypatch) -> None:
    import io
    import json as _json

    monkeypatch.setenv("GROQ_API_KEY", "status-test-key-1")

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    def fake(request, timeout=5.0):
        assert request.headers.get("Authorization") == "Bearer status-test-key-1"
        return _Resp(_json.dumps({"data": []}).encode())

    monkeypatch.setattr(groq, "_urlopen", fake)
    groq._STATUS_CACHE.clear()
    body = client.get("/api/settings/ai-status").json()["groq"]
    assert body["working"] is True
    assert body["state"] == "working"
    assert "status-test-key-1" not in str(body)


def test_ai_status_red_when_key_rejected(client, monkeypatch) -> None:
    import io
    import urllib.error

    monkeypatch.setenv("GROQ_API_KEY", "status-test-key-2")

    def fake(request, timeout=5.0):
        raise urllib.error.HTTPError(
            request.full_url, 401, "Unauthorized", {}, io.BytesIO(b"{}")
        )

    monkeypatch.setattr(groq, "_urlopen", fake)
    groq._STATUS_CACHE.clear()
    body = client.get("/api/settings/ai-status").json()["groq"]
    assert body["working"] is False
    assert body["state"] == "not_working"
    assert "rejected" in body["detail"]


def test_key_never_appears_in_settings_api(client) -> None:
    put = client.put("/api/settings", json={"groq_api_key": FAKE_KEY})
    assert put.status_code == 200
    assert FAKE_KEY not in put.text
    assert put.json()["groq_key_set"] is True
    assert "groq_api_key" not in put.json()

    got = client.get("/api/settings")
    assert got.status_code == 200
    assert FAKE_KEY not in got.text
    assert got.json()["groq_key_set"] is True

    cleared = client.put("/api/settings", json={"groq_api_key": ""})
    assert cleared.status_code == 200
    assert FAKE_KEY not in cleared.text
    assert cleared.json()["groq_key_set"] is False
