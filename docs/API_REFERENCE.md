# API reference

> "Natural, meaning-safe rewriting with an honest style signal."

Base path `/api`. Interactive OpenAPI is served at `/api/docs` by the app
itself; this file is the stable human-readable map (generated from the app's
OpenAPI paths on 2026-12-17).

## Conventions

- **Auth:** depends on `PHRASIA_AUTH_MODE` — `local` (no credential needed,
  loopback only), `token` (shared Bearer), `jwt` (Bearer or httpOnly cookie
  from `/auth/login`), `oidc` (provider token or app session cookie).
  Auth/billing-webhook endpoints are the only unauthenticated routes.
- **Errors:** `{ "error": { "code": "...", "message": "..." } }` with the
  HTTP status carrying the class (401/403 auth, 404 not found,
  422 validation/policy, 429 quota/rate with `Retry-After` and `reset_at`
  where applicable, 503 not configured).
- **Limits:** 5,000 words and 200,000 chars per humanize request; app plan
  word quotas default to unlimited (`0` limits in `configs/plans.yaml`) and
  operators may override them with environment variables.
- **Streaming:** job events are `text/event-stream` with sequence ids;
  reconnect with `Last-Event-ID` to replay missed events.

## Auth

| Method & path | Purpose |
| --- | --- |
| `POST /auth/register` | Create a password account (jwt mode); sets session cookies |
| `POST /auth/login` | Sign in; sets session cookies |
| `POST /auth/refresh` | Rotate the refresh cookie into a new access token |
| `POST /auth/logout` | Revoke the refresh session and clear cookies |
| `GET /auth/me` | Current user + subscription status |
| `GET /auth/oidc/authorize` | Start OIDC authorization-code flow |
| `GET /auth/oidc/callback` | Provider callback; verifies ID token, issues session |

## Humanize and jobs

| Method & path | Purpose |
| --- | --- |
| `POST /humanize` | Synchronous rewrite (policy screen + quota first). Body: `text`, `tone`, `strength` (legacy), `level` 1–10, `purpose`, `locked_keywords`, dash/quote/clean toggles, `variation` |
| `POST /humanize/jobs` | Create durable job (202). `Idempotency-Key` header dedupes per user |
| `GET /humanize/jobs/{id}` | Job status, progress, `partial`, and `result` when done |
| `DELETE /humanize/jobs/{id}` | Cancel (queued immediately; running at next checkpoint) |
| `GET /humanize/jobs/{id}/events` | SSE progress/partials; `Last-Event-ID` resumes |
| `POST /humanize/sentence` | Re-humanize one sentence locally |
| `POST /humanize/alternatives` | Ranked fact-checked alternatives for one sentence |
| `POST /feedback` | Record accept/reject/edit feedback (example saving needs consent for hosted users) |
| `POST /export`, `POST /export/docx` | Download rewritten text as `.txt`/`.docx` |

Job creation and direct humanize both consume word quota before running;
duplicate idempotent submissions do not consume again. Plans default to
unlimited word quota (`0` limits), while request size limits still apply.
Humanize result `meta` reports `engine_mode`, `ai_mode` (`groq`, `ml` or
`rule`), `engine_model`, and honest `ai_note`/`ai_stats`; in `ml` mode
`ai_stats` includes `candidates_scored` and `candidates_changed`.

## Levels, settings, library, analysis

| Method & path | Purpose |
| --- | --- |
| `GET /levels` | Shipped edit levels with explicit targets (1–8) |
| `GET|PUT /settings` | Per-user settings (Groq key write-only; `engine_mode` `auto|api|ml|rule`; legacy `offline` normalizes to `ml`; legacy `ml_*` endpoint fields are removed/ignored). Settings UI edits only account, Groq key and local data controls. |
| `GET /settings/ai-status` | Groq reachability (`groq: {configured, working, state, model, detail}`), in-process ML readiness (`ml: {configured, working, state, model, detail, metrics, corpus}`) and current `engine_mode` for status pills. No API keys are returned. |
| `POST /settings/cache/clear`, `POST /settings/clear-history` | Clear cache / own document history |
| `POST|GET /settings/calibration`, `POST /settings/calibration/update` | Manual calibration log (diagnostic only) |
| `GET /documents`, `GET|DELETE /documents/{id}` | Own document history |
| `POST /plagiarism/check` | Similarity against own reference library |
| `GET|POST /plagiarism/references`, `DELETE /plagiarism/references/{id}` | Own reference documents |
| `POST /detector/check` | Calibrated style signal (probability + band + FPR note) |
| `POST /score` | Raw local pattern score (heuristic, not a detector score) |
| `POST /proofread` | Internal compare-only endpoint (not wired into the UI) |

## Billing, account, ops

| Method & path | Purpose |
| --- | --- |
| `GET /billing/plans` | Plan catalogue with quotas and purchasability |
| `GET /billing/subscription` | Current plan, status, and usage counters |
| `POST /billing/checkout` | Start Stripe Subscription Checkout (`{plan}`) |
| `POST /billing/portal` | Stripe Customer Portal session |
| `POST /billing/webhook/stripe` | Stripe webhooks (HMAC-verified, idempotent; no app auth) |
| `GET /account/privacy` | Retention, consent state, data categories, provider processing |
| `POST /account/training-consent` | Grant/revoke training-example consent (`{granted}`) |
| `DELETE /account` | Delete account data (`{confirm:true, password?}`) |
| `GET /ops/metrics` | Admin metrics: latency, queue depth, fallback/violation rates, cost |
| `GET /ops/audit` | Admin audit trail (metadata only) |
| `GET /health` | Liveness (auth-gated like other routers in hosted modes) |
