# Changelog

All notable changes to Phrasia are recorded here. This file follows the categories from [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- **Phase 0 baseline committed (`7268331`).** Discovery verified 664 tests
  passing, a valid 220-row dataset, no fake/simulated components and no
  secrets in the tree. A fresh local baseline run (`configs/baseline.yaml`,
  220 rows, 0 errors) reproduced the previous baseline exactly (all paired
  deltas 0.000; hard-violation rate 0.259, fact recall 0.983, proxy pass
  0.527). `runs/baseline/summary.json` is the only committed run artifact;
  report in `docs/PHASE_0_BASELINE.md`. No pipeline change.
- **Positioning unified.** All user-facing copy now uses *"Natural,
  meaning-safe rewriting with an honest style signal."* (README, SUMMARY,
  DECISIONS, HONESTY/ARCHITECTURE/API docs, frontend brand and Humanizer
  subtitle), superseding the earlier "powered by Groq" tagline. Absolute
  detector/guarantee phrasing was removed from user-facing copy even in
  negations, and a guard test (`tests/test_positioning.py`) scans the
  surfaces for forbidden claims and unverified speed/accuracy
  superlatives. No behaviour change.
- **Cross-cutting hardening.** Every shipped weight/threshold/level/model
  choice now lives in versioned YAML with schema validation
  (`configs/levels.yaml`, `plans.yaml`, new `models.yaml` +
  `rerank_weights.yaml`, and a stricter eval-config schema) instead of code
  constants; invalid configuration fails fast. Property-style fact-ledger
  tests (`tests/test_fact_ledger_properties.py`, seeded generators over
  numbers/dates/names/negations/quantifiers/modals/quotes/URLs) exposed and
  fixed a month-year date bug ("March 2024" truncated to "march 20", letting
  a year change pass). Docs: new `docs/ARCHITECTURE.md`,
  `docs/API_REFERENCE.md`, and `docs/HONESTY.md` (claims vs non-claims,
  dependency/secret audit results).
  **Migration notes:** legacy strengths keep mapping to levels (light→2,
  standard→5, deep→8) and are not yet deprecated; `GROQ_MODEL` still pins a
  single model, with the full chain now in `configs/models.yaml`;
  reranker defaults moved from code to `configs/rerank_weights.yaml` with
  identical values; Phase 5's owner migration moves legacy `default`-owner
  rows to the configured local user and hosted settings are per-user in the
  database (local file settings unchanged).
- **SaaS operating layer (Phase 5).** Real per-user auth with four modes
  (`local` loopback default, legacy `token`, built-in `jwt` email/password
  with PBKDF2 hashes, short-lived HS256 access tokens and revocable hashed
  refresh sessions in httpOnly cookies, and `oidc` RS256 verification
  against a provider JWKS); the shared `default` owner is gone (legacy rows
  migrate to the named local user) and every document/reference/analysis/
  feedback/calibration/job row is owner-scoped. Plans in `configs/plans.yaml`
  enforce daily/monthly word quotas atomically at submission (429 with
  `reset_at` + `Retry-After`). Stripe billing via REST (checkout + portal)
  with HMAC-verified, idempotency-claimed webhooks, plan changes, and
  dunning grace. Abuse controls: DB-backed IP/user rate limits, body-size
  cap, prompt-injection/content-policy screening, and a metadata-only audit
  log. Observability: JSON structured logs with request ids, request/error
  tables, admin `/api/ops/metrics` (latency, queue depth, fallback and
  violation rates, cost per request when pricing is configured), deduped
  alert rules, and optional OTLP tracing. Privacy: retention purge
  (`PHRASIA_RETENTION_DAYS`), `DELETE /api/account`, and opt-in-only
  training consent (off by default). Local single-user mode is unchanged.
  See `docs/SAAS_OPERATIONS.md`.
- **Fine-tuning gate assessment (Phase 4): NO-GO.** `docs/FINETUNE_DECISION.md`
  finds the gate unmet: local candidate-count scaling saturates (N=3 vs N=2
  +0.022, CI includes 0, 4 of 78 rows change) but the Groq orchestration is
  unmeasured, the built meaning-safe preference set is only 32 SFT examples /
  40 proxy-labelled pairs from 22 prompts (`eval/finetune_data.py` →
  `eval/data/finetune/`), labels would be judged by the selecting proxy, and
  this environment has no GPU or training stack. No model was trained or
  shipped; the decision doc records re-entry criteria (Groq dev plateau,
  larger human-checked data, independent meaning metric, approved compute,
  pre-registered held-out ship gates).
- **Fine-grained edit levels, 5,000-word documents, durable jobs and SSE
  streaming (Phase 3).** Levels 1-10 in `configs/levels.yaml` replace the
  three strengths with explicit targets (max % sentences restructured,
  lexical substitution rate, clause reordering, burstiness target, forbidden
  transformations); the local engine enforces rule/operation allowlists plus
  a deterministic per-level sentence budget, and the Groq prompt receives
  the same numbers. `python -m eval.levels` (40 dev rows, local) shows
  monotonic change with meaning damage rising gently to 0.0030; levels 9-10
  stay **unshipped** because the Groq path is unmeasured there and level 10
  showed no measurable change over level 9. The word cap rises 1,500 → 5,000
  with paragraph chunking, overlap context and a shared fact ledger
  (`backend/core/chunking.py`). Jobs move from memory to a durable
  SQLite-backed queue (`job_queue`/`job_events`) with configurable workers
  (`PHRASIA_MAX_WORKERS`), retries, `Idempotency-Key` deduplication and
  cancellation; `GET /api/humanize/jobs/{id}/events` streams progress and
  partial results over SSE with `Last-Event-ID` replay, and the UI consumes
  it. Measured local latency (single samples, level 5): 1,009 words
  1,484 ms, 3,010 words 4,343 ms, 4,996 words 6,923 ms (fact recall 0.990
  at 5k). See `docs/LEVELS.md`.
- **N-best generation and meaning-safe reranking (Phase 2).**
  `backend/core/rerank.py` scores rewrite candidates with configurable weights
  (calibrated human probability 0.35, meaning, fluency, style drift,
  burstiness, soft-warning penalty) after a hard fact filter that is never a
  weighted term. The Groq path can request up to N candidates per batch
  (adaptive to paragraph length and a provider-call budget), caches identical
  paragraphs, and ranks every gated survivor. The local path supports the same
  eval-only N-best switch. An offline ablation on the local alternatives engine
  (dev split, 78 rows ≤200 words) showed N=3 vs N=1 p(human) +0.075
  (95% CI [0.010, 0.155], significant) with 0 hard violations and fact recall
  0.999; the Groq paragraph-level gain is not yet measured because the
  free-plan quota is unavailable. See `docs/RERANK_ABLATION.md`.
- **Calibrated style signal (Phase 1).** `backend/detector/` turns the local
  pattern score into a calibrated probability: isotonic regression fitted on
  the dev split only, a 90% bootstrap uncertainty band, and probabilities
  clamped to 1-99% so the product never shows a hard 0% or 100% authorship
  claim. `POST /api/detector/check` and the Style Signal page now show
  "Style signal: X% likelihood of AI-like style (±Y). May misclassify casual
  or non-native writing." with per-sentence raw pattern intensity (explicitly
  not calibrated) and the pattern highlighter as the explanatory layer. The
  eval harness reports AUROC, AUPRC, ECE, Brier, FPR by human group and AI
  recall. A transformer backbone is *not* shipped: the project forbids heavy
  ML dependencies and no weights, training corpus or GPU are available; the
  `Backbone` protocol is the extension point. Docs: `docs/DETECTOR_DATA.md`,
  `docs/DETECTOR_MODEL_CARD.md`, calibration plot in `docs/assets/`.
- **Evaluation harness (Phase 0).** A new `eval/` package, separate from the
  unit tests, with a versioned 220-row dataset (`eval/data/prompts.v1.jsonl`:
  200 human-written controls plus 20 repository AI inputs, 65,540 word tokens,
  split 180 dev / 40 frozen held-out), a real-provider runner
  (`python -m eval.run`), paired-run comparison with bootstrap confidence
  intervals (`python -m eval.compare`), a regression gate
  (`python -m eval.gate`), and a 20-prompt dev-only CI smoke subset. Reports
  record config/dataset hashes, git SHA, seed and provider availability.
  Metrics cover fact-ledger recall/precision and hard/soft violations,
  changed-text share, grammar/readability/reference-LM deltas, latency
  p50/p95, token/cost accounting, and fallback/repair rates. The internal
  proxy is labelled a heuristic signal; external detector adapters are opt-in,
  probability-based and off by default. `PyYAML` is now a dev dependency.
- **Current-state discovery.** `docs/CURRENT_STATE.md` records the verified
  rewrite pipeline, where candidates are generated and ranked (including the
  0.06 composite AI-pattern term), where input and provider limits are enforced,
  the fixture inventory, and where Groq is mocked. It also lists the assumptions
  that could not be verified from the code.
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

- **Coverage-first humanization instead of synonym cycling.** The guide and
  prompts require every eligible prose sentence to come back genuinely changed:
  a prose sentence with at least four words outside protected spans must not be
  returned word for word, and a cosmetic edit (connector insertion, one synonym
  swap, deletion-only, punctuation-only) does not count. Headings, list items,
  protected spans and very short fragments are exempt. A hard final gate
  (`ai.final_changed_gate`) rejects partial rewrites, fluency breaks and hard
  fact issues; when Groq is configured, `humanizer` enforces it per paragraph and
  returns a controlled 422 instead of a fake success. The over-edit score
  penalizes candidate content words that appear nowhere in the source, so a
  synonym-heavy candidate goes to repair/ranking instead of being accepted for
  its low pattern count. Candidate ranking now follows hard gates → unchanged/
  coverage → fluency → unsupported new details → cosmetic → meaning →
  naturalness → context fit → moderate structure → minimal unnecessary changes,
  with the AI-pattern score only as a supporting signal, and the local ranker no
  longer pays a large bonus for distance from the source — safe minimal change
  beats aggressive change.
- **Proposition-first coverage rewriting.** The guide and prompts require
  preserving each sentence's proposition (actor, action, receiver, event order,
  time, quantity, negation, certainty, cause/contrast/condition) while still
  changing the wording and structure of every eligible prose sentence. There is
  no forced minimum edit distance: a small structural edit that removes a strong
  pattern tell is accepted, while a tiny synonym-only edit is not. If a sentence
  cannot be changed without risking meaning, the Groq path fails closed with a
  retryable error rather than silently keeping it; the local-only path keeps the
  sentence and labels it unchanged. The fact ledger flags lost/added cause,
  contrast, or condition relations as soft proposition warnings.
- **Positioning:** "Natural, meaning-safe rewriting with an honest style signal." Text is sent to Groq only when Groq mode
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

### Fixed

- **Possessive proper names no longer count as missing.** A curly apostrophe
  in the source (`Reuben’s`) split the ledger token, while the cleaned
  candidate kept `Reuben's`, so `fact_ledger.validate` reported a false hard
  `missing_name`. The name check now accepts the possessive form. Found by the
  new evaluation baseline; pinned by `tests/test_fact_ledger.py`.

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

