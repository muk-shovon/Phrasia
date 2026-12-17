# Honesty statement: what Phrasia does and does not claim

> "Natural, meaning-safe rewriting with an honest style signal."

This page is the plain-language contract for users, operators, and reviewers.
Anything not listed under "Claims" should be read as **not claimed**, even if
a neighbouring feature sounds similar.

## What Phrasia does

- **Rewrites text with checks.** Groq (when a key is configured), an
  in-process Python-trained ML engine (a pruned trigram language model plus
  logistic-regression reranker that scores and selects safe rule candidates
  on this machine), or a local deterministic rule engine proposes rewrites.
  Every candidate is checked
  locally against the original with a fact ledger: numbers, percentages,
  currencies, units, dates, times, URLs, names, negations, quantifiers,
  modals, quotes/citations/code, actions, and relations. Hard violations
  reject the candidate; they are never outvoted by a score.
- **Shows a calibrated style probability, not a verdict.** The style signal
  reports a probability of AI-like style with an uncertainty band and the
  standing note: *"Style signal: X% likelihood of AI-like style (±Y). May
  misclassify casual or non-native writing."* On the eval corpus (threshold
  0.5): AUROC 0.983, ECE 0.015, natural-human false-positive rate 5/192
  (2.6%, 95% CI 1.1–6.0%). Casual human FPR rests on n=1 and non-native FPR
  is not estimable from this corpus — see `docs/DETECTOR_MODEL_CARD.md`.
- **Offers measurable edit levels.** Levels 1–8 ship with explicit targets
  (restructure ceilings, substitution rates, clause-reordering rules);
  monotonicity and a meaning-damage curve were measured locally
  (`docs/LEVELS.md`). Levels 9–10 are defined but **not shipped** because
  their Groq path is unmeasured and level 10 showed no distinct local change.
- **Runs long documents and durable jobs.** Up to 5,000 words per request,
  chunked with a shared fact ledger; jobs persist in SQLite, stream partial
  results over SSE, and survive restarts. Measured local latency (single
  samples, level 5): 1,009 words 1.48s, 3,010 words 4.34s, 4,996 words 6.92s.
- **Ships free for everyone with no word quota.** All plan word limits in
  `configs/plans.yaml` default to 0 (unlimited); operators can still set
  `PHRASIA_PLAN_<NAME>_DAILY_WORDS` / `_MONTHLY_WORDS` if they explicitly
  want a cap. Rate limits and content screening remain server-side.
  User text is **never used for training by
  default**; hosted example-saving requires explicit opt-in consent, and
  account deletion removes the user's data.

## What Phrasia does not claim

- **No authorship verdicts and no detector guarantees.** No output is
  presented with an absolute authorship score in either direction, and
  nothing here promises any third-party detector will accept rewritten
  text. Probabilities are clamped to 1–99%
  precisely so the UI cannot display a hard verdict.
- **No generative LLM weights or fine-tuned transformer are shipped.** The
  Local ML engine is a small pure-Python statistical artifact
  (`backend/engine/data/ml_model.json.gz`, about 0.85 MB) trained locally from
  15 US public-domain books (`TRAINING_BOOKS` in `eval/build_dataset.py`; 12
  train books and 3 held-out books, split by book). It contains a pruned
  trigram language model and a logistic-regression naturalness reranker; it
  scores and selects rule-generated candidates and **cannot generate
  free-form prose**. It is not trained on the frozen v1 eval rows or on user
  text. The pattern engine is heuristic rules plus isotonic calibration
  fitted on a 220-row corpus of mostly 19th-century prose and repository
  fixtures. The training books are **not** used to train Groq or any LLM,
  and the frozen v1 eval dataset is unchanged. Phase 4 transformer fine-tuning
  was assessed and **not** pursued (`docs/FINETUNE_DECISION.md`); no
  fine-tuned transformer is in the product.
- **No Groq quality numbers.** Groq-path N-best gains, Groq latency, and Groq
  level behaviour are implemented and unit-tested but **unmeasured**
  (free-plan quota unavailable during Phases 2-5). For the in-process ML
  engine, held-out book-sentence classification metrics are accuracy 0.8167,
  AUROC 0.8812, and held-out LM perplexity 1598.86; these measure
  natural-vs-patterned sentence scoring, not end-to-end rewrite quality. In
  ML mode the model only re-scores safe rule candidates; sentences with no
  safe candidate remain unchanged. Published local-engine measurements are
  labeled as such.
- **No meaning-preservation proof.** The fact ledger catches the categories
  above; semantic drift outside them (fine entailment, tone subtleties) can
  still occur and is surfaced only as soft warnings. Meaning damage near
  0.0030 on the local curve is a lower bound, not a guarantee — embedding/NLI
  adapters exist but are disabled by default.
- **No security beyond what is configured.** Local mode is a single-user
  loopback tool, not a hosted service. Hosted controls (JWT/OIDC auth,
  quotas, billing, audit) are real but depend on operator configuration
  (strong secrets, TLS, current dependencies) and on a single-process SQLite
  deployment; horizontal scaling would require externalizing the rate-limit
  and queue stores.
- **No cost figures without pricing.** Cost-per-request is `null` unless
  token pricing is configured and provider usage is reported; the product
  never prints $0.00 for an unpriced run.
- **No fake components.** Benchmarks call the real provider or say they
  didn't run; unit tests use fake transports only where labeled; the UI's
  primary screen is Humanize · Copy · Regenerate with honest Groq and
  in-process ML status pills. Features that could not be verified (entailment,
  Groq gains, fine-tuned transformer models) are absent rather than simulated.

## Dependency and secret hygiene (audited 2026-12-17)

- `pip-audit` over `requirements.txt` + `requirements-dev.txt`: **no known
  vulnerabilities**. `pip check`: no broken requirements.
- `npm audit` (frontend): **0 vulnerabilities**.
- Repo secret scan (key/token/JWT/private-key patterns over source, docs,
  and configs, excluding local data): **no matches**. Secrets live only in
  the environment (`GROQ_API_KEY`, `PHRASIA_JWT_SECRET`, `STRIPE_*`,
  `PHRASIA_AUTH_TOKEN`) or the git-ignored local settings file; `.env` and
  `data/` are git-ignored.
- Re-run before any public deploy: `python -m pip_audit -r requirements.txt
  -r requirements-dev.txt`, `cd frontend && npm audit`, and rotate any
  credential that has ever been pasted into an issue, log, or screenshot.

## School/publisher disclosure

AI-assisted rewriting may itself be disclosable under academic or publisher
policies. Phrasia is a writing aid; it does not advise concealing AI use.
