# Phase report: free for all, public-domain books, in-process ML, engine selector

Status: implementation complete, local verification green; all work left
uncommitted for user review (nothing committed or pushed).

Scope: product code, bundled pure-Python statistical model artifact, frontend
and docs. Frozen eval dataset (`eval/data/prompts.v1.jsonl`) unchanged; no new
dependencies; no transformer/LLM training stack.

## Earlier commits in this phase

| Commit | Change |
| --- | --- |
| `013de1d` | **Free for everyone, no word quota.** `configs/plans.yaml` daily/monthly limits set to `0` (unlimited) for all plans; `max_words_per_request: 5000` kept. Settings UI shows usage only, no upgrade/billing prompts. Optional `PHRASIA_PLAN_<NAME>_*` env overrides remain. |
| `a0ee756` | **Public-domain training books + corpus fetcher.** Added nine US public-domain books to `TRAINING_BOOKS` (`eval/build_dataset.py`): Huckleberry Finn, The Call of the Wild, Anne of Green Gables, Frederick Douglass, Walden, The Jungle, Tom Sawyer, Emma, Frankenstein. `scripts/fetch_training_corpus.py` writes clean paragraphs into git-ignored `data/corpus/books/`; frozen `BOOKS` unchanged so `python -m eval.build_dataset` still reproduces v1 (220 rows, 65,540 words). |
| `b88d426` | **Superseded external offline provider + first selector.** Added `backend/core/local_llm.py` (Ollama/LM Studio OpenAI-compatible endpoint), `offline_ml_*` settings, `engine_mode=offline` and status probing. This design is superseded by the in-process ML engine below; the external endpoint client and settings fields have been removed in the current uncommitted work. |
| `0e1f3f7` | **UI: engine buttons and status pills.** Humanizer engine buttons persisted via `/api/settings`; rebuilt `frontend/dist`. Settings controls from this commit were later simplified. |
| `d2f1c15` | **Docs for the selector phase.** Updated README, API/architecture/honesty/data docs and this report. |

## Current uncommitted work: in-process Python-trained ML

- **Trained artifact:** `backend/engine/data/ml_model.json.gz` (~0.85 MB) is
  built by `python -m backend.engine.train --corpus data/corpus --output
  backend/engine/data/ml_model.json.gz` using only the Python standard library
  and 15 public-domain books (12 train books / 3 held-out books, split by
  book). It contains a pruned trigram language model (12,000-word vocab) and a
  standardized logistic-regression naturalness classifier. Held-out
  book-sentence metrics: accuracy **0.8217**, AUROC **0.9330**, LM perplexity
  **1245.31** (6,000 held-out examples from 1,500 sentences; 12,000 train
  examples). The classifier also learns tense-consistency features
  (`tense_delta`, `tense_match`) and the LM uses held-out-tuned interpolation
  weights. Wikipedia extracts (`data/wiki_corpus/`) extend the LM and the
  classifier training set; the 3 held-out books stay untouched. Held-out
  examples are not added back into the shipped classifier.
- **In-process scoring:** `backend/engine/ml.py` loads the artifact in-process
  and provides `available`, `info`, `reload`, `usage`, `reset_usage`,
  `record_candidates`, `mark_document`, `tokenize`, `lm_logprob`, `features`,
  `score_delta`, `naturalness`, `score_document`. `backend/engine/humanize.py`
  scores both skill pre-pass edits and safe rule candidates with
  `0.35 * score_delta(source, candidate)` and records honest
  `candidates_scored` / `candidates_changed`. It is a candidate scorer and
  selector, **not a generative LLM**; when no safe candidate exists the
  sentence remains unchanged.
- **Humanizer wiring:** `backend/core/humanizer.py` selects `groq`, `ml`, or
  `rule` for `engine_mode` `auto|api|ml|rule` (legacy `offline` normalizes to
  `ml`; unknown modes default to `auto`). Auto chooses Groq when a key is
  configured, else ML when the model is available, else rule. ML mode returns
  `ai_mode: "ml"`, `engine_mode: "ml"`, `engine_model: "ml-v1"`, honest
  `ai_stats`, and a note stating it is a statistical model/reranker and no
  text left the machine. Legacy `offline_model`/`offline_models` fields are
  gone. Chunk merging preserves `ml` mode and merges stats/models.
- **False changed-result error fixed:** the hard final changed-coverage gate is
  now applied only to real Groq rewrites (`provider == "groq"`). The local ML
  reranker and deterministic rule engine return checked results honestly
  instead of raising `"Humanization could not produce a valid changed result;
  please retry"` when a safe sentence stays unchanged. Groq failure/limit
  semantics and their tests are preserved.
- **Removed external endpoint design:** deleted `backend/core/local_llm.py`;
  removed `offline_ml_*` fields from settings defaults/load/save/schemas and
  routes; `routes_humanize.py` no longer wraps a local endpoint context;
  `eval/provider.py` supports `ml` mode and reports `ml` availability instead
  of `offline_models`; `GET /api/settings/ai-status` returns `groq`, `ml`
  (`ml.info()`) and `engine_mode`. Legacy stored `offline_ml_*` keys are
  scrubbed on save and ignored on load.
- **UI and Settings:** Humanizer engine choices are Auto / Groq API / Local ML
  / Rule engine with a `mlStatusPill` reading `/api/settings/ai-status`
  (`ml` working/trained state); wording no longer mentions external model
  servers, Ollama, LM Studio or offline ML. Settings page keeps only Account,
  Groq API key add/replace/remove, usage, and Clear history/cache; all
  rewriting options stay in Humanizer. Frontend typecheck and Vite build pass;
  `frontend/dist` rebuilt.
- **Grammar fixes found while probing ML:** connective `however` replacement
  no longer glues `still` to the next word (`; still proponents`), and skill
  a/an agreement fixes `a important` to `an important` after word
  substitution. Eval smoke `grammar_error_delta` remains `-0.250` (no
  regression) and hard-violation deltas are zero.
- **Eval harness:** `eval/run.py --provider` now accepts `local`, `rule`,
  `groq`, `api`, `ml`, `offline`, `auto`; `eval/scoring.py` no longer labels
  ML mode as a fallback and leaves token usage null (no provider call).

## Honest scope limits

- **Not an LLM and not generative.** The pure-Python model cannot write
  free-form prose; it scores/selects rule/skill candidates under the same fact
  ledger, validators, grammar checks and final selection gates. No
  torch/transformers/peft/trl or new dependencies were added.
- **No model training on eval or user text.** Training uses only `TRAINING_BOOKS`
  in git-ignored `data/corpus/books/`; frozen v1 eval rows and user text are
  not training data. No Groq or LLM weights are trained.
- **Metrics are sentence-scoring metrics.** Held-out accuracy/AUROC/perplexity
  measure natural-vs-patterned book sentence classification, not rewrite
  quality or detector outcomes. No detector-bypass or guaranteed-human wording.
- **Real Groq quality/latency remains unmeasured** (free-plan quota
  unreliable). ML quality is unit-tested and smoke-evaluated; candidate
  coverage is limited to sentences where the rule/skill engine produces safe
  candidates (plain factual sentences may remain unchanged by design).

## Verification and metrics

Tests:

- `python -m pytest -q`: **675 passed** (full suite after ML, eval and test
  updates; includes `tests/test_local_ml.py` covering model loading and
  held-out metrics, `score_delta`, ML humanizer metadata, no false changed
  error, ML selection influence, selector matrix/missing-model fallback,
  rule mode never calling providers, settings normalization/scrubbing and
  `ai-status`). Local ML rewrite now generates distinct candidates and
  passes factual and grammatical gates.
- Frontend: `npm.cmd run typecheck` and `npm.cmd run build` passed; rebuilt
  `frontend/dist`.

Local smoke evaluation (no provider mocked; 20 paired prompts):

| Run | Command | Gate |
| --- | --- | --- |
| Rule path after changes | `python -m eval.run --config configs/smoke.yaml --provider local --out runs/smoke-ml-phase-local --force` | passed (`eval.gate` vs `eval/data/smoke_baseline.json`) |
| In-process ML path | `python -m eval.run --config configs/smoke.yaml --provider ml --out runs/smoke-ml-engine --force` | passed (`eval.gate` vs `eval/data/smoke_baseline.json`) |

Both runs: hard-violation rate **0.1000**, soft-violation rate **0.6000**,
fact recall **0.9930**, error rate **0.0000**, grammar delta **-0.250**.
All gate deltas are **0.0000**.

Paired `python -m eval.compare runs/smoke-before-phase runs/smoke-ml-phase-local`
(rule path, before vs after this phase; 95% paired bootstrap CI): all headline
metrics delta `0.000` with CI `[0.000, 0.000]`; latency p50 185.75 -> 206.23 ms
(single-run noise).

Paired `python -m eval.compare runs/smoke-ml-phase-local runs/smoke-ml-engine`
(ML vs rule on same 20 prompts): hard violation 0.100 -> 0.100 (delta 0.000),
fact recall 0.993 -> 0.993 (delta 0.000), error 0.000 -> 0.000, fallback 0.000
-> 0.000, changed sentence share 0.507 -> 0.512 (delta 0.006, 95% CI
[0.000, 0.017]), grammar delta unchanged -0.250. ML mode selected `ml-v1` for
all 20 rows and participates via candidate scoring; the smoke metric set
cannot show a quality win from ML, only no regression.

## Open questions / blockers

1. Real Groq eval remains blocked by free-plan quota; provider quality is
   still unmeasured.
2. Candidate coverage of the pure-Python ML path depends on rule/skill
   candidates; broader generation would require a different model class and
   dependency policy, which is out of scope under the current no-new-deps
   decision.
3. All uncommitted files are left for user review/commit; nothing was pushed.
