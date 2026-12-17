# Architecture

> "Natural, meaning-safe rewriting with an honest style signal."

Phrasia is a meaning-safe writing editor: an LLM (Groq when configured), an
in-process Python-trained statistical ML engine (which scores and selects safe
rule-generated candidates), or a deterministic local rule engine proposes
rewrites, and local checks decide what may ship. This document describes the components, data flow, trust
boundaries, and where configuration lives. Operator detail is in
`docs/SAAS_OPERATIONS.md`; the claim-by-claim honesty ledger is
`docs/HONESTY.md`; endpoint details are in `docs/API_REFERENCE.md`.

## System view

```mermaid
flowchart LR
  Browser[Browser UI<br/>frontend/src] -->|HTTPS, cookies/Bearer| API[FastAPI app<br/>backend/main.py]
  API --> Auth[Auth + ownership<br/>backend/auth.py, api/deps.py]
  API --> Humanize[Humanizer<br/>core/humanizer.py]
  Humanize --> Groq[Groq provider<br/>core/groq.py]
  Humanize --> ML[In-process trained ML scorer<br/>engine/ml.py + data/ml_model.json.gz]
  Humanize --> Local[Local engine<br/>engine/humanize.py]
  Humanize --> Ledger[Fact ledger<br/>core/fact_ledger.py]
  API --> Jobs[Durable job queue<br/>api/jobs.py]
  Jobs --> Humanize
  Jobs --> SSE[SSE progress/partials<br/>/events]
  API --> DB[(SQLite<br/>db/repository.py)]
  API --> Stripe[Stripe API + webhooks<br/>billing.py]
  API --> OIDC[OIDC provider JWKS<br/>auth.py]
```

One process serves the API, the built frontend (`frontend/dist`), and the job
workers (thread pool). SQLite (WAL) is the only store. Groq and Stripe are
optional egress; the in-process ML engine loads a bundled ~0.85 MB statistical
artifact from disk and makes no network call; OIDC is an optional inbound
trust anchor. With no keys set, everything runs locally.

## Request flows

**Direct rewrite** — `POST /api/humanize`: authenticate (mode-dependent) →
policy screen → atomic quota consumption → `humanizer.humanize` → response
with diff, sentence records, validation summary, and document/version ids
persisted for the owner.

**Job rewrite** — `POST /api/humanize/jobs`: same screens, then a durable
`job_queue` row (payload snapshots locked keywords and owner; the per-user
Groq key is re-resolved at execution, never stored in the payload). Workers
emit progress/partial events to the append-only `job_events` log;
`GET .../events` replays them over SSE with `Last-Event-ID` resume. Jobs
survive restarts (startup requeues `running` rows), retry unexpected errors
(`PHRASIA_JOB_ATTEMPTS`), and support cancellation.

**Rewrite core** — `humanizer.humanize` canonicalizes purpose/register/
strength-or-level, resolves the engine selector (`auto` = Groq key, else
in-process ML model when available, else rule; `api`/`ml`/`rule` force one
path; legacy `offline` normalizes to `ml`), then either calls Groq per
paragraph batch (protected spans masked, candidates hard-gated, optionally
N-best reranked) with repair and local fallback, or runs the local engine. In
`ml` mode the local engine generates safe rule/skill candidates and the
in-process model scores them against the source before selection; Groq's
changed-coverage final gate does not apply to local modes. Documents over
the chunk size are split at paragraph boundaries with previous-paragraph
context and one shared fact ledger (names/numbers forwarded as locks).

**Meaning safety** — the fact ledger extracts numbers, percentages,
currencies, units, dates, times, URLs, names, negations, quantifiers,
modals, quotes/citations/code, actions and relations. Hard violations
(missing/changed values in those categories) **reject** candidates before
any scoring; soft warnings surface in the UI/report but never override the
hard filter. The reranker then scores survivors on calibrated human
probability, meaning, fluency, style drift, burstiness, and soft penalties.

## Module map

| Area | Code | Tests |
| --- | --- | --- |
| App/middleware | `backend/main.py`, `backend/observability.py` | `test_saas_layer.py`, `test_api.py` |
| Auth/ownership | `backend/auth.py`, `backend/api/deps.py` | `test_saas_layer.py` |
| Plans/quota | `backend/plans.py`, `configs/plans.yaml` | `test_saas_layer.py`, `test_crosscutting.py` |
| Billing | `backend/billing.py`, `backend/api/routes_billing.py` | `test_saas_layer.py`, `test_crosscutting.py` |
| Humanize pipeline | `backend/core/humanizer.py`, `ai.py`, `groq.py`, `alternatives.py` | `test_humanizer.py`, `test_nbest.py`, `test_groq_mode.py`, `test_local_ml.py` |
| Local engine | `backend/engine/` (rules, morphology, operations, skill scanner) | `test_engine*.py`, `test_rules.py`, `test_skill_*.py` |
| In-process ML | `backend/engine/ml.py`, `train.py`, `data/ml_model.json.gz` | `test_local_ml.py` |
| Fact ledger | `backend/core/fact_ledger.py` | `test_fact_ledger.py`, `test_fact_ledger_properties.py` |
| Reranking | `backend/core/rerank.py`, `configs/rerank_weights.yaml` | `test_rerank.py`, `test_crosscutting.py` |
| Style signal | `backend/detector/` (isotonic calibration, bootstrap bands) | `test_style_signal.py`, `test_detector.py` |
| Levels | `backend/levels.py`, `configs/levels.yaml` | `test_levels.py` |
| Chunking/jobs/SSE | `backend/core/chunking.py`, `backend/api/jobs.py` | `test_phase3_jobs.py` |
| Policy/audit | `backend/core/policy.py`, `audit_events` | `test_saas_layer.py`, `test_crosscutting.py` |
| Privacy | `backend/api/routes_account.py`, retention purge | `test_saas_layer.py` |
| Eval harness | `eval/` (dataset, runner, scoring, gate, ablation, levels, latency) | `test_eval_harness.py` |

## Data stores (SQLite tables)

`users`, `sessions` (refresh hashes), `subscriptions`, `webhook_events`,
`usage_counters`, `rate_limits`, `documents`/`versions`,
`reference_documents`, `analyses`, `feedback`, `example_pairs`,
`calibration_log`, `job_queue`/`job_events`, `audit_events`,
`request_logs`, `error_events`, `alert_events`, `assets`, `rule_stats`.
All user-owned tables carry `owner_id`; the repository layer
(`backend/db/repository.py`) is the only SQL gateway.

## Configuration over code

Versioned YAML in `configs/` is schema-validated at load (fail fast, no
silent defaults): `levels.yaml` (edit targets + allowlists), `plans.yaml`
(quotas), `models.yaml` (Groq chain), `rerank_weights.yaml` (scoring
weights), and the eval profiles `baseline/smoke/groq/rerank.yaml`
(thresholds, gate limits, pricing). Secrets and deployment choices stay in
the environment (`PHRASIA_*`, `GROQ_API_KEY`, `STRIPE_*`, `PHRASIA_JWT_SECRET`),
never in the repo. Operational constants that remain in code are pacing and
engine internals, not product policy.

## Trust boundaries and failure behaviour

- **Browser → API:** cookies (httpOnly) or Bearer; every endpoint enforces
  auth mode server-side. The legacy `?token=` URL seed exists only for the
  operator-token mode.
- **API → Groq / in-process ML:** Groq only when a key is configured; text is
  sent to Groq solely on Humanize/alternatives actions. The local ML model is
  loaded in-process from the bundled artifact, sends no text anywhere, and
  only scores candidates already produced by the local rule/skill passes.
  Groq failures fall back per paragraph to the local engine; the UI states
  which mode produced the result. Missing ML artifacts fall back to the rule
  engine with an honest note.
- **API → Stripe/OIDC:** Stripe calls use the secret key server-side only;
  webhooks are signature-verified and idempotent. OIDC tokens are verified
  against provider JWKS before any user is created or matched.
- **Failure posture:** hard fact violations reject candidates (never ship);
  quota/rate/policy failures are explicit 429/422s with reset information;
  unhandled errors are logged with a request id and return a generic 500.
  Backwards compatibility: legacy strengths (`light`/`standard`/`deep` and
  stored modes) map to levels 2/5/8 until a future deprecation, announced in
  the changelog first.
