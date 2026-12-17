# SaaS operating layer (Phase 5)

Phrasia still runs as a single-process local app by default. This layer adds
the controls needed to expose it to many users without changing that default:
real per-user auth, server-side quotas, billing, abuse controls,
observability, and privacy deletion. Nothing here is client-side security
theatre — every control below is enforced on the server.

## Auth (`backend/auth.py`, `PHRASIA_AUTH_MODE`)

| Mode | Who it is for | How it works |
| --- | --- | --- |
| `local` (default) | Loopback single-user dev | One configured user (`PHRASIA_LOCAL_OWNER_ID`, default `local-user`). `run.py` refuses non-loopback binds in this mode. |
| `token` | Existing operator deployments | Legacy shared bearer (`PHRASIA_AUTH_TOKEN`) mapped to one operator user (`PHRASIA_TOKEN_OWNER_ID`, plan `PHRASIA_TOKEN_PLAN`). Retained for compatibility; prefer `jwt`/`oidc` for real users. |
| `jwt` | Built-in accounts | `POST /api/auth/register|login|refresh|logout`. PBKDF2-HMAC password hashes; 15-minute HS256 access tokens (`PHRASIA_JWT_SECRET`, ≥16 chars, required); opaque refresh tokens stored **only as SHA-256 hashes** in `sessions`, single-use with rotation and server-side revocation. Delivered as httpOnly cookies (`access_token` on `/api`, `refresh_token` on `/api/auth`); bearer tokens also accepted for API clients. |
| `oidc` | Clerk/Auth0/any OIDC provider | `GET /api/auth/oidc/authorize|callback` authorization-code flow; external tokens verified as RS256 against the provider JWKS (`PHRASIA_OIDC_ISSUER` discovery or `PHRASIA_OIDC_JWKS_URL`, audience `PHRASIA_OIDC_CLIENT_ID`). Users are upserted by `sub`; an app session cookie is then issued exactly like `jwt` mode. |

Every user-owned row (documents, references, analyses, feedback, calibration,
jobs) is scoped by `owner_id`; cross-user reads return 404, never the object.
Legacy rows under the old shared `default` owner are migrated to the local
user at startup. Per-user settings (including an optional personal Groq key)
live in the `users` table for hosted accounts, with the key encrypted at rest
under `PHRASIA_JWT_SECRET`; rotating that secret invalidates stored keys.
Set `PHRASIA_ADMIN_EMAIL` to make the first matching registered user an
administrator (the local/token operator users are administrators).

Hosted-mode checklist: strong `PHRASIA_JWT_SECRET`, `PHRASIA_AUTH_MODE=jwt`
or `oidc`, `PHRASIA_PUBLIC_BASE_URL=https://…`, `PHRASIA_COOKIE_SECURE=1`
(or TLS termination), and a TLS reverse proxy. `run.py` refuses non-loopback
binds until one hosted mode is actually configured.

## Plans and quotas (`configs/plans.yaml`)

**Phrasia is free for everyone with no word quota.** All plans in
`configs/plans.yaml` set daily and monthly word limits to `0`, which the
repository treats as unlimited; the Settings UI shows usage only and no
upgrade/billing prompts. `max_words_per_request` remains 5,000 words.

The quota machinery still exists for operators who explicitly want a cap:
set `PHRASIA_PLAN_<NAME>_DAILY_WORDS` / `_MONTHLY_WORDS` (or edit the plan
file). Consumed words are recorded **at submission** for `POST /api/humanize`
and `POST /api/humanize/jobs` inside one `BEGIN IMMEDIATE` transaction over
`usage_counters` - concurrent submissions cannot overspend (covered by a
threaded test). Idempotent job resubmissions return the existing job without
consuming again. When a cap is configured, over-quota requests get `429` with
`code: quota_exceeded`, a human message, `reset_at`, the plan, current
usage/limits, and a `Retry-After` header. Quota is an API-layer control; the
internal eval harness calls the engine directly and is not metered.

## Billing (Stripe, `backend/billing.py`)

- `STRIPE_SECRET_KEY` + `STRIPE_PRICE_FREE|PRO|TEAM` enable
  `POST /api/billing/checkout` (Subscription Checkout) and
  `POST /api/billing/portal` (Customer Portal for plan changes/cancels).
  Unconfigured billing returns an honest `503 billing_not_configured`.
- `POST /api/billing/webhook/stripe` verifies Stripe's `t=…,v1=…` HMAC
  signature (300s tolerance, `STRIPE_WEBHOOK_SECRET`), claims the event id
  atomically in `webhook_events` (redelivery returns `duplicate: true`;
  a failed apply releases the claim so Stripe can retry), then applies
  `checkout.session.completed`, `customer.subscription.updated/deleted`,
  `invoice.payment_failed` (dunning: `past_due` with `dunning_started_at`;
  plan lapses to Free after `PHRASIA_DUNNING_GRACE_DAYS`, default 3) and
  `invoice.payment_succeeded`. Plan changes made in the portal arrive as
  subscription events and update quota immediately.

## Abuse controls

- Global per-IP rate limit (`PHRASIA_RATE_LIMIT_PER_MINUTE`, default 600) and
  stricter auth buckets (register 5/min, login 10/min, refresh 30/min),
  backed by the atomic `rate_limits` table. 429s carry `Retry-After` and a
  `reset_at` time. (Single-process SQLite counters; shard/Redis if you scale
  horizontally — the repository function is the seam.)
- Body-size cap (`PHRASIA_MAX_BODY_BYTES`, default 1 MB → 413) on top of the
  existing schema caps (200k chars, 5,000 words per humanize request).
- Prompt-injection/content policy (`backend/core/policy.py`) on humanize,
  sentence, and alternatives submissions: narrow high-confidence patterns for
  instruction override/secret extraction and explicit illegal-content
  requests. Benign security/crime/conflict vocabulary is not blocked. Blocks
  return `422 policy_violation` and are audit-logged with categories and a
  text fingerprint only — never the text.
- Audit log (`audit_events`): logins, logouts via refresh rotation failures,
  quota consumption/exhaustion, policy blocks, job submit/cancel, billing
  lifecycle, consent changes, and account deletion. Admins read it at
  `GET /api/ops/audit`.

## Observability

- Structured JSON logs to stdout with `request_id` (echoed as
  `X-Request-ID`), user id, route template, status, and duration.
- `request_logs`/`error_events` tables record every API request and every
  unhandled error (error type + truncated message, never user text).
- `GET /api/ops/metrics` (admin): request count and error rate, latency
  p50/p95/mean, queue depth and jobs-by-status, local-fallback rate,
  hard-violation rate over finished jobs, and cost per request when
  `PHRASIA_COST_INPUT_PER_MILLION` / `PHRASIA_COST_OUTPUT_PER_MILLION` are
  set (otherwise `null`, never fabricated).
- Alert rules are evaluated on each metrics read and deduplicated per rule
  per hour into `alert_events`: error rate >5% (≥20 requests), queue depth
  above `PHRASIA_ALERT_QUEUE_DEPTH` (default 50), fallback rate >50% or
  violation rate >20% (≥20 finished jobs). Alert on top of these records
  with your collector; there is deliberately no fake paging integration.
- Tracing: when `PHRASIA_OTLP_ENDPOINT` is set and the OpenTelemetry SDK is
  installed, request spans are exported via OTLP/HTTP; otherwise the
  request-id correlation in logs is the trace. `tracing_enabled` is reported
  in metrics so the state is never misrepresented.

## Privacy and retention

- `GET /api/account/privacy` states retention (`PHRASIA_RETENTION_DAYS`,
  default 90; startup purge deletes aged documents, references, analyses,
  feedback, calibration rows, request/audit/error logs, and rate windows),
  data categories, and provider processing (Groq only when a key is
  configured on the deployment).
- `DELETE /api/account` (confirm + password for password accounts) deletes
  the user's documents, jobs/events, references, analyses, feedback,
  calibration, usage, sessions, and subscription, then the user row; local
  operator accounts keep their system profile but lose their data and saved
  Groq key. Deletions are audit-logged.
- **No training on user text by default.** The trainable-example path
  (accepted feedback → example pairs) requires the account's explicit
  `training_consent` opt-in for hosted users
  (`POST /api/account/training-consent`, default off). The Phase 4 finetune
  builder only ever reads the eval corpus and excludes user data entirely.

## Local development remains the default

With no `PHRASIA_AUTH_MODE`, `python run.py` behaves exactly as before:
loopback, local user, no account needed. The Settings page Account card
shows the local user and works without sign-in.
