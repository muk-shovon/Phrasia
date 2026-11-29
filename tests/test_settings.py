"""Settings page defaults, saving and migration from removed provider keys."""
from __future__ import annotations

import json
import sqlite3

from backend.api.routes_settings import load_settings, save_settings
from backend.db import repository


def test_defaults_and_old_provider_keys_are_ignored() -> None:
    defaults = load_settings()
    assert defaults["mode"] == "basic"
    assert defaults["tone"] == "casual"
    assert defaults["variation_mode"] == "fixed"
    assert defaults["seed"] == 12345
    assert defaults["max_rounds"] == 1
    assert defaults["skip_extra_rounds_if_clean"] is True
    assert defaults["keep_unchanged_percent"] == 20.0
    assert defaults["locked_keywords"] == []

    from backend.api.routes_settings import SETTINGS_PATH

    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps({
        # removed hosted/LLM provider settings must be ignored, not crash
        "enabled": True,
        "preferred_provider": "groq",
        "provider_order": ["groq"],
        "models": {"groq": "x"},
        "offline_fallback": False,
        "temperature": 0.9,
        "timeout_seconds": 5,
        "target_density": 0,
        "api_key": "secret",
        # kept settings
        "mode": "ninja",
        "tone": "academic",
        "seed": 99,
        "locked_keywords": ["Phrasia"],
    }), encoding="utf-8")

    loaded = load_settings()
    assert loaded["mode"] == "ninja"
    assert loaded["tone"] == "academic"
    assert loaded["max_rounds"] == 4
    assert loaded["seed"] == 99
    assert loaded["locked_keywords"] == ["Phrasia"]
    assert "api_key" not in loaded
    assert "temperature" not in loaded
    assert "offline_fallback" not in loaded
    assert "provider_order" not in loaded

    saved = save_settings({"mode": "aggressive", "unknown_removed": "x", "max_rounds": 2})
    assert saved["mode"] == "aggressive"
    assert saved["max_rounds"] == 2
    on_disk = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    assert "unknown_removed" not in on_disk
    assert "api_key" not in on_disk


def test_llm_cache_table_is_dropped_and_other_data_kept(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    db = tmp_path / "phrasia.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE documents (id INTEGER PRIMARY KEY, title TEXT NOT NULL, source_type TEXT NOT NULL DEFAULT 'pasted', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE llm_cache (hash TEXT PRIMARY KEY, provider TEXT NOT NULL, output TEXT NOT NULL, created_at TEXT NOT NULL)")
    conn.execute("INSERT INTO documents (title, created_at, updated_at) VALUES ('keep', 'now', 'now')")
    conn.execute("INSERT INTO llm_cache (hash, provider, output, created_at) VALUES ('h', 'p', 'x', 'now')")
    conn.commit(); conn.close()

    monkeypatch.setattr(repository, "DB_PATH", db)
    repository.init_db()

    conn = sqlite3.connect(str(db))
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    assert "llm_cache" not in tables
    assert "documents" in tables
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
    conn.close()
