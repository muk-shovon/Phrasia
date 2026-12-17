# Phrasia

**Natural, meaning-safe rewriting with an honest style signal.**

Phrasia rewrites English text in the browser, checks every result against the original locally before accepting it, and lets you proofread the outcome.

**Phrasia is free for everyone, with no word quota.** Pick an engine with the **Auto / Groq API / Local ML** buttons on the Humanizer page (a **Rule engine** button is also available):

- **Auto (default):** uses Groq when an API key is set, otherwise the in-process **Local ML** engine when its trained model is available, otherwise the built-in deterministic rule engine.
- **Groq API:** sends text to Groq for creative rewriting when a key is configured.
- **Local ML:** runs Phrasia's bundled, locally trained pure-Python ML model on this machine. It contains a pruned trigram language model plus a logistic-regression reranker trained from public-domain books, and scores/selects rule-engine rewrite candidates. No external model server or network is used.
- **Rule engine:** deterministic local rewriting, always available as the final fallback.

Every candidate is checked locally against the original before acceptance. Groq performs creative rewriting when configured. Phrasia protects facts and validates output locally. The local deterministic engine is the fallback.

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

### Local ML flow (in-process)

- The trained model ships in `backend/engine/data/ml_model.json.gz` (about
  0.85 MB) and loads inside the Python process: no new dependencies, no GPU,
  no external model server, and no outbound network call for ML mode.
- It was trained locally from 15 public-domain Project Gutenberg books
  (`TRAINING_BOOKS` in `eval/build_dataset.py`) split by book into 12 train
  and 3 held-out books; the frozen eval fixtures are not training data.
  Rebuild the corpus and model with:

  ```bash
  python -m scripts.fetch_training_corpus
  python -m backend.engine.train --corpus data/corpus \
      --output backend/engine/data/ml_model.json.gz
  ```

- During rewriting the rule engine proposes safe candidates (including the
  skill pre-pass edits), and the trained model scores each candidate against
  the source with language-model and naturalness features. The model can
  choose a different safe candidate (for example a contraction or a
  restructured sentence) and its decision is recorded in result metadata
  (`ai_mode: "ml"`, `engine_model`, `ai_stats.candidates_scored` and
  `candidates_changed`). It never overrides the fact ledger, validators or
  grammar checks.
- **Scope limit:** this is a small statistical model and reranker, **not a
  generative LLM**. It selects among rule-generated candidates and cannot
  invent free-form prose. When no candidate is safe, the sentence stays as
  written; when the model is not trained/installed, ML mode falls back to the
  deterministic rule engine and says so.

### Validation flow (local, always)

Every candidate (Groq or local ML-selected rewrite) is checked locally
paragraph by paragraph before it can be accepted: structured fact-ledger comparison
(numbers, dates, names, URLs,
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
- Without a key, the local engine is the only path: deterministic rule+table rewriting plus, in ML mode, in-process scoring/selection of rule candidates. Same input + same seed + same model = same output. Local mode keeps processing on the user's machine.
- You can force the engine at any time with the **Auto / Groq API / Local ML / Rule engine** buttons on the Humanizer page. The Settings page only holds the Groq API key and local data controls; rewriting options live in the Humanizer.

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
- Local ML is a pure-Python statistical language model plus logistic-regression reranker trained on public-domain book sentences and Wikipedia extracts, not a generative LLM and not a transformer. Its held-out book-sentence metrics (accuracy 0.8217, AUROC 0.9330; LM perplexity 1245.31) measure natural-vs-patterned sentence classification, not end-to-end rewrite quality. It can only select among safe rule-generated candidates and leaves text unchanged when none is safe.
- Numbers, names, URLs, quotes, code and protected facts are preserved whenever possible. Hard violations reject a candidate rather than shipping it.
- Grammatical voice is never converted by the local engine, and Groq
  candidates must keep the original voice to be accepted.

## Run

```bash
python run.py
```

Works fully offline with no key (in-process trained Local ML engine and
deterministic rule engine). Python-only end users can use the committed
`frontend/dist/`; contributors use Node 20 for typecheck/build.

```bash
pytest
cd frontend
npm.cmd run typecheck   # Windows; npm run typecheck on macOS/Linux
npm.cmd run build
```

On Windows use `npm.cmd`, not `npm.ps1`. The test suite fakes or disables
Groq and uses no real network calls.

## Settings

`data/settings.json` on this machine. The Settings page shows the account,
Groq API key, and local data controls (clear history/cache); the Humanizer
page holds the rewriting controls (edit level, tone/register, purpose,
engine buttons). The backend still reads persisted **locked keywords** and
preferences for backward compatibility.

- **Edit level:** 1 (Minimal) to 8 (Deep) are shipped; 9-10 are defined in
  `configs/levels.yaml` but withheld until their meaning-safety curve is
  measured on the Groq path too (see `docs/LEVELS.md`). Legacy stored modes
  (Basic/Aggressive/Enhanced/Deep) map to levels 2/5/8/8. Documents may be
  up to 5,000 words; longer texts are chunked with a shared fact ledger and
  streamed paragraph by paragraph.
- **Tone/register** and **Purpose** guide the Groq prompt and the local
  engine; they never change facts.
- **Engine:** `auto` (Groq key, else in-process ML, else rule), `api` (Groq),
  `ml` (in-process trained model, `offline` is accepted as a legacy alias), or
  `rule` (built-in deterministic engine). The Humanizer page has one-click
  **Auto / Groq API / Local ML / Rule engine** buttons.
- **Groq API key:** write-only. Saved keys display as `****` and are never
  returned by the API.
- **Local ML model:** bundled at `backend/engine/data/ml_model.json.gz` and
  trained locally from public-domain books. There is no endpoint URL or
  model-server configuration; legacy stored `offline_ml_*` fields are ignored
  and scrubbed on save.
- **Locked keywords:** words/phrases that must never change. Numbers, names,
  citations, code, quotes, URLs, and technical terms are also protected.
- The old `target_score` key remains loadable in existing settings files
  (and accepted by the API) but is no longer shown in the UI: the production
  rewrite does not use it as a stopping threshold, so presenting one would
  be misleading. Calibration rows are a manual log only — the local pattern
  signal is never scaled to, or trained on, external detector percentages.

Buttons: **Save API key**, **Remove Groq key**, **Clear history**,
**Clear cache**.

## Accounts, plans and going public

Local mode (the default) needs no account. For a public deployment, set
`PHRASIA_AUTH_MODE=jwt` with a strong `PHRASIA_JWT_SECRET` (built-in
email/password accounts, short-lived access tokens, revocable refresh
sessions) or `PHRASIA_AUTH_MODE=oidc` with your provider's issuer/client
(Clerk/Auth0/any OIDC). Every user gets their own documents, jobs, settings,
settings. **Phrasia is free for all with no word quota** (`configs/plans.yaml`
sets daily/monthly limits to 0 = unlimited; operators can still set
`PHRASIA_PLAN_FREE_DAILY_WORDS` etc. if they explicitly want a cap). Legacy
Stripe billing endpoints remain only for old deployments that configure them;
the UI shows no upgrades or quotas. Rate limits, prompt-injection/content
screening, an audit log,
admin metrics at `/api/ops/metrics`, retention purging, and account
deletion are built in — and user text is **never** used for training unless
the account explicitly opts in. Full operator guide: `docs/SAAS_OPERATIONS.md`.

## Engine and data

- Groq client: `backend/core/groq.py` (urllib only) with pacing/retries.
- In-process ML: `backend/engine/ml.py` loads `backend/engine/data/ml_model.json.gz`
  and scores rule candidates; `backend/engine/train.py` trains the pruned
  trigram LM and logistic-regression reranker with the Python standard library.
  No external model endpoint or new dependency is used.
- Training corpus helpers: `scripts/fetch_training_corpus.py` downloads 15 US
  public-domain books (listed in `TRAINING_BOOKS` in `eval/build_dataset.py`)
  into git-ignored `data/corpus/books/`; `python -m backend.engine.train`
  rebuilds the shipped ML artifact. The frozen v1 eval dataset is unchanged.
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
