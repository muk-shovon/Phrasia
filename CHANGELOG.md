# Changelog

All notable changes to Phrasia are recorded here. This file follows the categories from [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- **Optional Groq rewriting.** When a Groq API key is configured (Settings
  field or `GROQ_API_KEY`; `PHRASIA_GROQ=off` disables it), Humanize sends
  text to Groq with purpose, tone/register, strength, and locked keywords in
  the prompt (default model `openai/gpt-oss-120b`, `GROQ_MODEL` to pin one,
  free-plan fallback models otherwise). The local deterministic engine is
  the fallback per paragraph and for whole documents, and the only path
  without a key. The key is write-only and is never logged or returned.
- **Local validation.** A structured fact ledger checks every candidate
  (numbers/dates, names, URLs, quotes/citations/code, negations,
  quantifiers, modals, exact actions, entity/date/temporal order, roles,
  added/dropped content) alongside anchor, voice, length, and grammar
  checks. Hard issues reject and trigger one repair attempt with typed
  hints; soft issues are shown as warnings. Free-plan rate limits trigger
  pacing, alternate-model retries, repair, or local fallback.
- **Proofread.** `POST /api/proofread` reports meaning status, exact
  changed values, grammar/layout warnings, style tells, and risky sentences,
  with an optional safe-correction suggestion. It never edits text itself.
- **Sentence alternatives.** On-demand ranked alternatives
  (`POST /api/humanize/alternatives`) with local quality signals; applying
  or reverting a sentence uses stable sentence identity.

### Changed

- **Deep humanization instead of synonym cycling.** The guide and prompts no
  longer force every sentence to change: AI-like sentences are rebuilt
  thoroughly, sentences that already read naturally may stay as written, and
  ordinary words must not be upgraded to rarer synonyms or given added
  detail. Acceptance now only rejects copied sentences that still carry a
  pattern tell, and the over-edit score penalizes candidate content words
  that appear nowhere in the source, so a synonym-heavy candidate goes to
  repair/ranking instead of being accepted for its low pattern count.
  Candidate ranking now follows hard gates → unsupported new details →
  meaning → naturalness → context fit → moderate structure → minimal
  unnecessary changes, with the AI-pattern score only as a supporting
  signal, and the local ranker no longer pays a large bonus for distance
  from the source — safe minimal change beats aggressive change.
- **Proposition-first conservative rewriting.** The guide and prompts now
  require preserving each sentence's proposition (actor, action, receiver,
  event order, time, quantity, negation, certainty, cause/contrast/
  condition), changing the minimum wording needed, and keeping the sentence
  unchanged when preservation is not confident. There is no forced minimum
  edit distance: a small edit that removes a strong pattern tell is
  accepted, while a tiny synonym-only edit is not. The fact ledger flags
  lost/added cause, contrast, or condition relations as soft proposition
  warnings.
- **Positioning:** "A meaning-safe natural writing editor powered by Groq and checked locally by Phrasia." Text is sent to Groq only when Groq mode
  is enabled/configured; local mode keeps processing on the user's machine.
  The entries below describe an earlier provider-free step and are
  superseded by the optional-Groq design above.
- Removed the **"Target AI-signal score"** Settings control: the stored
  `target_score` key stays loadable for old settings files but the
  production rewrite does not use it as a stopping threshold. The local
  pattern signal is now labelled consistently everywhere (including the
  calibration log, which reports a diagnostic ratio only and never scales
  the signal to external detector percentages).
- Humanizer page: all primary actions (Humanize, Proofread, Copy,
  Regenerate, Download .txt/.docx, Use as input), Groq/local status with
  model and fallback state, validation report, and meaning-safety status
  are visible and wired; `HumanizeMeta.mode` is typed as the legacy label
  it is, with `ai_mode` carrying the actual provider.

### Changed (earlier provider-free step, superseded)

- **No network / no model.** Phrasia is fully offline-capable and deterministic. No external API, no API key, no outbound network call at runtime, no neural/transformer/ML-framework model, no heavy dependency, no local model download. Online deployment means hosting Phrasia itself. Same input + same seed = same output.
- Removed LLM provider code (`backend/engine/llm/`, provider classes, prompts, transport, chain, provider settings, `data/.env` provider keys, `POST/GET/DELETE /api/settings/keys`, `POST /api/settings/test`, `POST /api/settings/cache/clear` provider cache). No `LLMUnavailable`. No `mode`, `provider`, `offline_fallback`, `temperature`, `max_tokens`, `timeout_seconds`, `target_density` provider fields.
- Rebuilt Settings page provider-free: Mode Basic/Aggressive/Enhanced/Ninja; Tone; Variation fixed seed vs new each time; target score; max rounds 1-4; skip extra rounds if clean; keep-unchanged percent; locked keywords; Save settings; Clear history; Clear cache.
- Safe migration drops `llm_cache`. Old provider settings are ignored without errors. Other user data is kept.
- Replaced "online-first" wording. `SUMMARY.md`, `README.md`, `DECISIONS.md`, `docs/NOTES.md` updated. Only your own server receives text in online deployment; nothing leaves your machine at runtime. No detector-performance claims.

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

