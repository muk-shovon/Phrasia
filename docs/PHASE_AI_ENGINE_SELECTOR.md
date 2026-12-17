# Phase report: free for all, training corpus, offline ML, engine selector

Status: implementation complete, local verification green; awaiting approval.
Scope: product and docs only. No frozen eval dataset or shipped model change.

## What changed (by commit)

| Commit | Change |
| --- | --- |
| `013de1d` | **Free for everyone, no word quota.** `configs/plans.yaml` daily/monthly limits set to `0` (unlimited) for all plans; `max_words_per_request: 5000` kept. Settings UI shows usage only, no upgrade/billing prompts. Optional `PHRASIA_PLAN_<NAME>_*` env overrides and quota machinery remain for operators. |
| `a0ee756` | **Public-domain training books + corpus fetcher.** Added nine US public-domain books to `TRAINING_BOOKS` (`eval/build_dataset.py`): Huckleberry Finn, The Call of the Wild, Anne of Green Gables, Frederick Douglass, Walden, The Jungle, Tom Sawyer, Emma, Frankenstein. `scripts/fetch_training_corpus.py` writes clean paragraphs into git-ignored `data/corpus/books/`; `tests/test_training_corpus.py` covers the split. Frozen `BOOKS` is unchanged, so `python -m eval.build_dataset` still reproduces the v1 dataset (220 rows, 65,540 words). |
| `b88d426` | **Offline ML provider + engine selector.** New `backend/core/local_llm.py` (urllib only) calls an OpenAI-compatible `/v1/chat/completions` endpoint such as Ollama, LM Studio or llama.cpp. Default URL `http://127.0.0.1:11434/v1`, default model `qwen2.5:3b`. URLs are restricted to loopback/private/link-local/`.local` hosts unless `PHRASIA_OFFLINE_ML_ALLOW_ANY_HOST=1`. `engine_mode` (`auto`, `api`, `offline`, `rule`) added to settings/API; `_run_humanize` resolves the owner's settings and wraps both provider contexts. `humanizer.humanize` runs the same paragraph pipeline, fact ledger, validators, reranker and final gate for Groq and offline ML; `meta.ai_mode` is `groq`, `offline_ml` or `rule`, with honest `ai_note` and model fields (`groq_model`/`groq_models` kept, `offline_model`/`offline_models` added). `GET /api/settings/ai-status` now probes both Groq and offline ML. `eval/provider.py` maps `local` to `rule` and `groq` to `api` and reports the actual model chain. |
| `0e1f3f7` | **UI: engine button and offline ML controls.** Humanizer page adds an **Engine** row with one-click **Auto / Groq API / Offline ML** buttons persisted via `/api/settings`, plus Groq and offline ML status pills. Settings adds engine selector, offline ML enable toggle, local URL and model fields; page copy states the plan is free with no word quota. `frontend/dist` rebuilt (typecheck and Vite build passed). |
| docs commit | README, `HONESTY.md`, `DATA_SOURCES.md`, `SAAS_OPERATIONS.md`, `API_REFERENCE.md`, `ARCHITECTURE.md`, `FINETUNE_DECISION.md` and this report updated to match the new behavior. |

## Honest scope limits

- **Books are not model training.** The nine added books feed the local
  corpus fetcher and the existing optional stdlib trigram trainer. They are
  not used to train Groq or any shipped LLM, no user text is included, and
  the frozen v1 eval dataset is untouched.
- **Offline ML is a user-installed local model, not a bundled model.**
  Phrasia ships no weights and does not fine-tune a model (the Phase 4
  no-go in `FINETUNE_DECISION.md` still stands: no GPU, no allowed
  transformer stack, no independent meaning metric). The local endpoint
  sits behind the same fact gate and falls back per paragraph to the rule
  engine when unreachable or rejected.
- **No real-provider quality numbers were produced in this phase.**
  Groq quality/latency remains unmeasured (free-plan quota unreliable).
  Offline ML was verified with fake local HTTP transports and loopback
  status probing; no real local model was available to benchmark, so no
  quality claim is made for it.
- **No attribution/verdict claims.** Tagline and honesty contract stay:
  "Natural, meaning-safe rewriting with an honest style signal." No
  detector-bypass or guaranteed-human wording.

## Verification and metrics

Tests:

- `python -m pytest -q`: **671 passed** (includes 5 new tests in
  `tests/test_local_ml.py`: URL safety, think-tag stripping/usage, offline
  engine path, forced rule mode, settings roundtrip/sanitization).
- Frontend: `npm.cmd run typecheck` and `npm.cmd run build` passed; rebuilt
  `frontend/dist` committed.
- Existing Groq/rule coverage still passes (`test_groq_mode.py`,
  `test_ai_mode.py`, `test_humanizer.py`, `test_crosscutting.py`,
  `test_saas_layer.py`).

Local smoke evaluation (deterministic rule path; no provider mocked, provider
mode `local`, n=20 paired prompts):

- Before: clean detached worktree at `a0ee756` (parent of the offline ML /
  selector commit), `python -m eval.run --config configs/smoke.yaml --out runs/smoke-before-phase --force`.
- After: `runs/smoke` at HEAD code, same command and config.
- Gate (`python -m eval.gate --config configs/smoke.yaml --current runs/smoke --baseline eval/data/smoke_baseline.json`): **passed**.
- Hard violation 0.1000, soft violation 0.6000, fact recall 0.9930,
  fact precision 0.9870, error rate 0.0000, all gate deltas 0.0000.

Paired `python -m eval.compare runs/smoke-before-phase runs/smoke`
(provider mode `local`, n=20 prompts, 95% paired bootstrap CI):

| Metric | Before | After | Delta | 95% CI |
| --- | ---: | ---: | ---: | ---: |
| Hard-violation rate | 0.100 | 0.100 | 0.000 | [0.000, 0.000] |
| Soft-violation rate | 0.600 | 0.600 | 0.000 | [0.000, 0.000] |
| Fact recall | 0.993 | 0.993 | 0.000 | [0.000, 0.000] |
| Fact precision | 0.987 | 0.987 | 0.000 | [0.000, 0.000] |
| Local proxy pass rate | 0.350 | 0.350 | 0.000 | [0.000, 0.000] |
| Error rate | 0.000 | 0.000 | 0.000 | [0.000, 0.000] |
| Fallback rate | 0.000 | 0.000 | 0.000 | [0.000, 0.000] |
| Unchanged rate | 0.050 | 0.050 | 0.000 | [0.000, 0.000] |

All other metrics also show delta 0.000 [0.000, 0.000]. Latency is
single-run noise: p50 185.75 -> 170.43 ms, p95 2372.57 -> 2216.39 ms. Token
counts are null (missing provider usage, not zero).

## Regressions found and handled

- First full test run exposed two contract tests coupled to old wording:
  `test_phase8_frontend.py` expected the old "Groq is not configured"
  string, and `test_phase9_docs.py` expected three README sentences that the
  rewrite had dropped. README restored those statements; tests were updated
  to cover the new offline ML and no-key wording. Re-run: 671 passed.
- No hard-violation, fact-recall or error regression (all smoke deltas zero).

## Open questions / blockers for next phase

1. Offline ML has no real-model benchmark yet (needs a machine with
   Ollama/LM Studio or similar and an agreed eval config); no numbers should
   be claimed until then.
2. Real Groq eval remains blocked by free-plan quota; provider quality is
   still unmeasured.
3. UI engine buttons were built and typechecked but not re-verified against
   a restarted live server in this phase.
