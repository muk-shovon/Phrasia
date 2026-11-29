# Phrasia summary

Phrasia is a **deterministic local humanizing workspace**. It is fully offline-capable. Online deployment means hosting Phrasia itself on your server; it does **not** mean external AI APIs. There is no API key, no outbound network call at runtime, no neural/transformer/ML-framework model, no heavy dependency, no local model download.

## Engine

Pure lookups and light arithmetic over curated JSON/SQLite assets. `backend/engine/` keeps `clean`, `blocks`, `sentences`, `protect`, `plan`, `rules`, `ranker`, `validators`, `skill.scan`, `apply_skill`, `assemble`. Voice features are removed. Grammatical voice is never changed; passive voice is flagged for review only. Same input + same seed = same output.

The current offline rule engine is intentionally small; later steps add segmentation+tagging, proxy scoring, a larger static asset pipeline, operations, meaning guard, planner and audit loop. Nothing here requires runtime network.

## Settings (provider-free)

`data/settings.json`. Removed hosted/LLM fields are ignored. Kept settings: `mode` (basic/aggressive/enhanced/ninja), `tone`, `variation_mode`, `seed`, `target_score`, `max_rounds`, `skip_extra_rounds_if_clean`, `keep_unchanged_percent`, `locked_keywords`. Buttons: Save settings, Clear history, Clear cache. Safe migration drops `llm_cache`; keeps other data. Old provider settings are ignored.

## Local data

SQLite `data/phrasia.db`. No `llm_cache`. Voice `style_profiles` table remains removed (backup-then-drop migration). `example_pairs`, `feedback`, references, history stay local. Not everything leaves the machine; nothing does at runtime.

## Tests

`pytest`, `npm run typecheck`, `npm run build`. No-network test monkeypatches sockets/HTTP. No provider/mock-provider tests.

## Privacy

No external API, no key, no outbound network. Online mode uses your own server; offline mode runs locally. Only your own server receives data in online deployment. Results are a writing aid; third-party detectors are probabilistic; no "guaranteed", "undetectable", or "100% human" claims. School/publisher AI-disclosure rules still apply.
