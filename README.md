# Phrasia

**Natural, meaning-safe rewriting with an honest style signal.**

Phrasia rewrites English text in the browser, checks every result against the original locally before accepting it, and lets you proofread the outcome.

Groq performs creative rewriting when configured. Phrasia protects facts and validates output locally. The local deterministic engine is the fallback.

## How rewriting works

### Groq flow (when configured)

- Add a key in **Settings → Groq API key**, or set `GROQ_API_KEY` in the
  server environment (the environment variable wins over the saved key).
  Set `PHRASIA_GROQ=off` to disable Groq even with a key present.
- Text is sent to Groq only when Groq mode is enabled/configured. That happens when you click Humanize (or request sentence alternatives) with a key set. Without a key, nothing leaves your machine.
- The prompt carries your selected **purpose, tone/register, edit level
  (1-10, `configs/levels.yaml`), and locked keywords**
  (`backend/engine/data/humanize_guide.md`). The model chain lives in
  `configs/models.yaml` (default `openai/gpt-oss-120b`, fallbacks
  `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`); `GROQ_MODEL` pins a single
  model. The models that actually answered are shown in the result status.
- API keys are not shown in logs or responses. The settings API returns only
  `groq_key_set: true/false`; the key itself lives in the local
  `data/settings.json` and is sent only as an Authorization header to Groq.

### Validation flow (local, always)

Every Groq candidate is checked locally paragraph by paragraph before it can
be accepted: structured fact-ledger comparison (numbers, dates, names, URLs,
quotes, citations, code, negations, quantifiers, modals, exact actions),
anchor/voice/length checks, and grammar sanity. Hard fact problems reject
the candidate and trigger a repair call with specific hints; soft problems
(entity/date/temporal order, roles, added or dropped content) surface as
warnings in the validation report. The same ledger powers the warnings shown
per sentence in the UI.

### Fallback flow

- If a Groq candidate fails validation after repair, that paragraph falls
  back to the local deterministic engine; if no paragraph can be rewritten by
  Groq, the whole document uses the local engine. The status text says which
  happened and why.
- Free Groq limits may trigger repair or fallback. Rate limits (429) are paced per model, retried with the alternate model, and finally handled by the local engine instead of failing the document.
- Without a key, the local engine is the only path: deterministic rule+table rewriting, same input + same seed = same output. Local mode keeps processing on the user's machine.

### Proofread flow

**Proofread** compares the current rewrite with the original locally and
reports meaning changes, exact changed numbers/names/quotes/URLs/negations/
quantifiers/modals, grammar and layout warnings, style tells, and risky
sentences. It never changes text on its own: when a purely mechanical fix is
safe it returns a corrected suggestion that you apply (or revert) yourself.

## Honest limits

- Results are a writing aid. The local pattern score is not a commercial AI-detector score. It is a heuristic writing-pattern signal calibrated to a probability on this project's eval corpus; it is not an authorship verdict.
- Style-signal false-positive rate on natural human text in the eval corpus: 2.6% (5/192, 95% CI 1.1-6.0%) at threshold 0.5. Casual human text has only n=1 (0/1 flagged) and no natural non-native human text exists in the corpus, so those FPRs are not established. Details: `docs/DETECTOR_MODEL_CARD.md`.
- No system can guarantee that every detector will classify text as human.
  Third-party detectors are probabilistic and may still flag output. School
  and publisher AI-disclosure rules still apply.
- Some sentences intentionally remain unchanged when rewriting risks meaning.
- Numbers, names, URLs, quotes, code and protected facts are preserved whenever possible. Hard violations reject a candidate rather than shipping it.
- Grammatical voice is never converted by the local engine, and Groq
  candidates must keep the original voice to be accepted.

## Run

```bash
python run.py
```

Works fully offline with no key (local engine only). Python-only end users
can use the committed `frontend/dist/`; contributors use Node 20 for
typecheck/build.

```bash
pytest
cd frontend
npm.cmd run typecheck   # Windows; npm run typecheck on macOS/Linux
npm.cmd run build
```

On Windows use `npm.cmd`, not `npm.ps1`. The test suite fakes or disables
Groq and uses no real network calls.

## Settings

`data/settings.json` on this machine. The Settings page initializes the
Humanizer controls (mode → strength, tone/register, purpose), and the
backend reads **locked keywords** from Settings whenever a request does not
supply its own. Other stored preferences (variation, seed, rounds) are kept
for compatibility.

- **Edit level:** 1 (Minimal) to 8 (Deep) are shipped; 9-10 are defined in
  `configs/levels.yaml` but withheld until their meaning-safety curve is
  measured on the Groq path too (see `docs/LEVELS.md`). Legacy stored modes
  (Basic/Aggressive/Enhanced/Deep) map to levels 2/5/8/8. Documents may be
  up to 5,000 words; longer texts are chunked with a shared fact ledger and
  streamed paragraph by paragraph.
- **Tone/register** and **Purpose** guide the Groq prompt and the local
  engine; they never change facts.
- **Groq API key:** write-only. Saved keys display as `****` and are never
  returned by the API.
- **Locked keywords:** words/phrases that must never change. Numbers, names,
  citations, code, quotes, URLs, and technical terms are also protected.
- The old `target_score` key remains loadable in existing settings files
  (and accepted by the API) but is no longer shown in the UI: the production
  rewrite does not use it as a stopping threshold, so presenting one would
  be misleading. Calibration rows are a manual log only — the local pattern
  signal is never scaled to, or trained on, external detector percentages.

Buttons: **Save settings**, **Clear history**, **Clear cache**,
**Remove Groq key**.

## Accounts, plans and going public

Local mode (the default) needs no account. For a public deployment, set
`PHRASIA_AUTH_MODE=jwt` with a strong `PHRASIA_JWT_SECRET` (built-in
email/password accounts, short-lived access tokens, revocable refresh
sessions) or `PHRASIA_AUTH_MODE=oidc` with your provider's issuer/client
(Clerk/Auth0/any OIDC). Every user gets their own documents, jobs, settings,
and word quota (`configs/plans.yaml`; over-quota returns 429 with the reset
time). Optional Stripe billing (checkout, portal, signed idempotent
webhooks, dunning grace) activates when `STRIPE_SECRET_KEY` and price ids
are set. Rate limits, prompt-injection/content screening, an audit log,
admin metrics at `/api/ops/metrics`, retention purging, and account
deletion are built in — and user text is **never** used for training unless
the account explicitly opts in. Full operator guide: `docs/SAAS_OPERATIONS.md`.

## Engine and data

- Groq client: `backend/core/groq.py` (urllib only) with pacing/retries.
- AI rewriting/validation: `backend/core/ai.py`; fact ledger:
  `backend/core/fact_ledger.py`; local engine: `backend/engine/` (clean,
  blocks, sentences, protect, plan, rules, ranker, validators, skill scan,
  planner, audit). `backend/engine/data/ai_patterns.json` is the
  26-section pattern catalog (`docs/reference/humanizer-SKILL.md`).
- Sentence alternatives are ranked by local quality signals
  (`backend/core/quality.py`) and only generated on request.
- SQLite `data/phrasia.db` stores documents, versions, references,
  analyses, feedback, and calibration logs locally. Nothing is sent
  anywhere except the Groq calls described above when you use Groq mode.

## Docs

`SUMMARY.md`, `DECISIONS.md`, `CHANGELOG.md`, `docs/NOTES.md`,
`docs/THIRD_PARTY.md`, `docs/DATA_SOURCES.md`, `docs/ARCHITECTURE.md`,
`docs/API_REFERENCE.md`, `docs/HONESTY.md`, `docs/LEVELS.md`,
`docs/SAAS_OPERATIONS.md`, `docs/CURRENT_STATE.md`, `eval/README.md`.
`AUDIT.md` and `PLAN.md` are historical records of an earlier refactor;
this README describes the current system.
