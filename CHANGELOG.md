# Changelog

All notable changes to Phrasia are recorded here. This file follows the categories from [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed

- **No network / no model.** Phrasia is fully offline-capable and deterministic. No external API, no API key, no outbound network call at runtime, no neural/transformer/ML-framework model, no heavy dependency, no local model download. Online deployment means hosting Phrasia itself. Same input + same seed = same output.
- Removed LLM provider code (`backend/engine/llm/`, provider classes, prompts, transport, chain, provider settings, `data/.env` provider keys, `POST/GET/DELETE /api/settings/keys`, `POST /api/settings/test`, `POST /api/settings/cache/clear` provider cache). No `LLMUnavailable`. No `mode`, `provider`, `offline_fallback`, `temperature`, `max_tokens`, `timeout_seconds`, `target_density` provider fields.
- Rebuilt Settings page provider-free: Mode Basic/Aggressive/Enhanced/Ninja; Tone; Variation fixed seed vs new each time; target score; max rounds 1-4; skip extra rounds if clean; keep-unchanged percent; locked keywords; Save settings; Clear history; Clear cache.
- Safe migration drops `llm_cache`. Old provider settings are ignored without errors. Other user data is kept.
- Replaced "online-first" wording. `SUMMARY.md`, `README.md`, `DECISIONS.md`, `docs/NOTES.md` updated. Only your own server receives text in online deployment; nothing leaves your machine at runtime. No "guaranteed/undetectable/100% human".

### Removed

- `backend/engine/llm/` (`base.py`, `chain.py`, `meaning.py`, `providers.py`, `retrieval.py`, `settings.py`, `transport.py`, `rewrite.py`, `sentence_ops.py`, `__init__.py`, `prompts/`, `seed_examples.json`).
- `backend/api/routes_settings.py` provider routes replaced by local-only settings routes. Removed `backend/api/schemas.py` `KeyRequest`, `ProviderRequest`, provider `SettingsUpdate` fields.
- `llm_cache` table.
- `tests/test_llm.py`, `tests/test_sentence_pipeline.py` (LLM provider tests). Added `tests/test_no_network.py`, `tests/test_settings.py`.
- Voice features removed for now; can be re-added later. `style_profiles` table (backup-then-drop), `/api/style-profiles`, `style_profile_id`, style-profile UI, `samples_for`, `samples_block`, "match my voice". Grammatical `Voice`/`Passive voice` catalog references kept but no active/passive rewriting. No git backups made; review this list before committing yourself.
## 2026-11-24 — Local app and frontend refactor

### Added

- FastAPI backend with a Vite and TypeScript frontend.
- Local plagiarism reference workflow, document history, style-signal page, and text/DOCX export.
- Two-column Humanizer interface, diff review, accessibility improvements, and the current visual design.

### Changed

- Replaced the earlier UI and cloud-oriented storage structure with local browser pages and SQLite persistence.
- Consolidated API routes and page modules around the local application.

## 2026-11-23 — Initial repository

### Added

- Initial Phrasia application and repository structure.

