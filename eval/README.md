# Phrasia evaluation harness

This package measures the product. It is separate from the unit tests: unit
tests pin behavior, the harness tells us what the current pipeline actually
does on a fixed corpus.

Phase 0 goal: make claims measurable before changing the pipeline. Nothing in
this package is a commercial authorship detector, and no number here is an
authorship verdict.

## Quick start

```bash
# Validate the committed dataset (no network, no provider).
python -m eval.dataset eval/data/prompts.v1.jsonl --minimum 200

# 20-prompt smoke subset used by CI (deterministic engine, no API key).
python -m eval.run --config configs/smoke.yaml --out runs/smoke
python -m eval.gate --config configs/smoke.yaml --current runs/smoke \
    --baseline eval/data/smoke_baseline.json

# Full local baseline.
python -m eval.run --config configs/baseline.yaml --out runs/baseline

# Real-provider baseline (needs GROQ_API_KEY; refuses to mock).
python -m eval.run --config configs/groq.yaml --out runs/groq-<date>

# Refit the style-signal calibration (dev split only) and its plot.
python -m backend.detector.fit

# Compare two runs, paired by prompt id, with bootstrap CIs.
python -m eval.compare runs/baseline runs/after --out runs/compare.md

# N-best + reranker ablation (local alternatives; dev split only).
python -m eval.ablation --config configs/baseline.yaml --out runs/ablation
```

Every run directory contains `results.jsonl` (one row per prompt),
`summary.json` (aggregates + metadata), `report.md` (readable report) and
`run.meta.json` (identity for safe `--resume`).

`--resume` continues a partial run; `--reuse` rebuilds `summary.json` and
`report.md` from existing `results.jsonl` without rewriting anything.

## Dataset

`eval/data/prompts.v1.jsonl` is the versioned artifact: 220 rows, 65,540
word tokens (the harness counts `[A-Za-z0-9']+`; whitespace splitting gives
64,861).

| Split | Rows |
| --- | ---: |
| dev | 180 |
| heldout | 40 |

| Source | Rows |
| --- | ---: |
| human | 200 |
| ai | 20 |

Length buckets are `short` (<150 words), `medium` (150-599) and `long`
(600+); rows were built under the then-current 1,500-word request limit
(the product cap is now 5,000 words).

Provenance:

- **Human controls (200):** deterministic paragraph windows from six
  Project Gutenberg books (public domain in the US), the repository's human
  fixture files, and eight short samples authored for this dataset to cover
  email, blog and L2 English. The manifest records book ids, titles, authors,
  and which rows are authored-to-spec.
- **AI inputs (20):** the repository's existing `ai_sample_*.txt` files and
  `ai_fixtures.json` entries. Their original source model is not recorded in
  the repository, so `source_model` is `unknown`. This is stated, not guessed.

Rebuild with `python -m eval.build_dataset` (downloads once into
`eval/data/cache/`, which is git-ignored). The JSONL is the artifact; the
runner never downloads.

Known dataset limits, stated plainly:

- The human corpus is mostly 19th-century literary and political prose. The
  eight authored email/blog/L2 rows are too few to represent those domains
  and were written to the eval spec, not collected from real writers. They
  are not a substitute for a natural modern corpus.
- Only 20 AI inputs are available, all short, and only 2 are in the held-out
  split. Their original source models are unrecorded, so this is not a
  multi-LLM corpus. AI-input findings are directionally useful, not a large
  sample.
- The local grammar checker is a sanity checker, not a parser. It catches
  unbalanced delimiters, double spaces and article agreement, but not most
  L2 tense/article errors; do not read a zero grammar delta on the L2 rows as
  grammar correction.
- Held-out rows are frozen by policy. Do not tune on them. Rebuilding the
  dataset changes every hash and invalidates comparisons; bump the dataset
  version instead.
- Public-domain text is not representative of every domain. Domain-level
  numbers with very few rows are reported for visibility, not conclusions.

## Metrics

Meaning:

- **Fact recall / precision:** multiset comparison of checkable ledger units
  (numbers, percentages, currencies, units, dates, times, URLs, protected
  spans, names, actions, negations, modals, quantifiers, hedges, temporal
  markers and medium/high-confidence relations).
- **Hard / soft violation rates:** `fact_ledger.validate` severity.
- **Optional embedding similarity and NLI entailment:** HTTP adapters, off by
  default, reported as `null` when not configured. They are never guessed.
- **Lexical similarity:** token-frequency cosine (cheap, explicitly not an
  embedding).

Fluency:

- **Grammar error delta:** sentences failing the local `grammar_sanity`
  check, after minus before. This is a local heuristic, not a parser.
- **Readability delta:** Flesch reading ease, after minus before.
- **Reference-LM perplexity delta:** a fixed unigram model from the shipped
  `backend/engine/assets/word_frequency.json`. It is a diagnostic, not a
  quality score; its absolute values are not comparable to neural LMs.

Change:

- **Unchanged rate:** exact match after whitespace normalization.
- **Changed word share:** 1 - share of source tokens retained.
- **Changed sentence share:** source sentences that do not survive verbatim.

Operations:

- Latency p50/p95, tokens per 1,000 words, cost per 1,000 words, fallback
  rate and repair rate.
- Token and cost metrics are `null` unless the provider reported usage and
  pricing is configured. Zero rates mean "not configured", never "$0.00".
- The Groq path's own changed-coverage gate is reported when it ran. Local
  mode does not run that gate, so the independent change metrics above are
  the honest substitute.

Detector:

- **Calibrated style signal** (`backend/detector/`): the local pattern engine
  as a raw backbone, mapped to a probability by isotonic regression fitted on
  the dev split only, with a bootstrap uncertainty band. Reported per run:
  AUROC, AUPRC, ECE (10 equal-frequency bins), Brier, FPR by human group,
  and AI recall at threshold 0.5. See `docs/DETECTOR_MODEL_CARD.md`.
- **Internal proxy pass rate:** the local 0-100 AI-pattern heuristic.
  `proxy_pass_threshold` defaults to 40. This is a review threshold chosen
  by the harness, not a commercial detector score.
- **External detector adapters:** configured in
  `metrics.external_detectors`, disabled unless `enabled: true`. The adapter
  must return a probability in `0..1`; endpoints that return a hard 0/100
  verdict are reported unavailable instead of being converted into fake
  precision. No external adapter is enabled by default.

## Baseline: current product, deterministic engine

`runs/baseline/` is a full 220-row run with `provider.mode: local` on commit
`12a4cb3`. It measures the deterministic fallback path, **not** Groq. The Groq
baseline cannot be produced while the free-plan daily quota is exhausted;
`configs/groq.yaml` is ready for when it is available.

| Metric | Value |
| --- | ---: |
| Hard-violation rate | 0.259 |
| Soft-violation rate | 0.446 |
| Fact recall | 0.983 |
| Fact precision | 0.985 |
| Local proxy pass rate | 0.527 |
| Unchanged rate | 0.064 |
| Changed sentence share | 0.404 |
| Grammar error delta | -0.073 |
| Readability delta | +5.68 |
| Latency p50 / p95 | 414 ms / 2,439 ms |
| Error rate | 0.000 |

Hard violations by code: `changed_quote` 46, `missing_negation` 9,
`missing_quantifier` 7, `missing_modal` 1, `missing_name` 1. All 57 affected
rows are human controls; the 20 AI inputs have zero hard violations. AI-input
latency p50 is 92 ms; human-control p50 is 449 ms.

What this means, without spin:

- The local engine rewrites inside quoted passages. That is a real
  meaning-safety bug, now measured, and the reason the baseline hard rate is
  high. Fixing it is a pipeline change, not a harness change.
- The local engine also drops negations/quantifiers in some long political
  prose, which the ledger correctly treats as hard.
- One `missing_name` was a ledger false positive on a possessive with a
  curly apostrophe (`Reuben’s` vs `Reuben's`). The ledger now accepts the
  possessive form; a unit test pins it. The remaining violations are real or
  still under investigation.
- Soft violations are dominated by `content_dropped` (68) and `added_claim`
  (48): the local engine's splitting/joining changes propositions more than
  its fact checks catch.

Do not present this baseline as evidence about Groq quality. Do not use the
held-out split to tune any of these failures.

## Style signal (Phase 1)

The Style Signal page and `POST /api/detector/check` return a calibrated
`p_ai` with a 90% bootstrap band, a confidence level, per-sentence raw pattern
intensity, and the exact wording:

> Style signal: X% likelihood of AI-like style (±Y). May misclassify casual
> or non-native writing.

It is never a pass/fail verdict. The calibration is fitted on dev windows
only (`backend/detector/data/calibration.v1.json`), and probabilities are
clamped to 1-99%.

Full 220-row run (source text, threshold 0.5):

| Metric | Value | 95% CI |
| --- | ---: | ---: |
| AUROC | 0.983 | [0.966, 0.996] |
| AUPRC | 0.959 | — |
| ECE (10 bins) | 0.015 | [0.011, 0.040] |
| Brier | 0.028 | — |
| AI recall | 0.85 (17/20) | — |
| FPR, all natural human text | 0.026 (5/192) | [0.011, 0.060] |

Held-out only: 40 rows, 2 AI, AUROC 0.974, ECE 0.047, Brier 0.037. The smoke
subset (20 rows) has ECE 0.114; it is too small to judge calibration.

The proposed ECE target is ≤0.05. It is met on cross-validation (0.017), the
full run and the held-out point estimate, but not on the smoke subset.

**FPR on casual and non-native human text:** casual natural text has n=1 and
FPR 0/1 (95% CI [0, 0.79]). Non-native natural text is not present in the
corpus, so its FPR is not estimable. The 8 authored-to-spec rows (email, blog,
L2) are reported separately at 0/8 and are not natural human text. These
groups are too small for a real fairness claim; see the model card.

## N-best + reranking (Phase 2)

`backend/core/rerank.py` is the reranker. Hard fact violations are a filter,
never a weighted term. Survivors get a configurable weighted score:
calibrated human probability (default weight 0.35, far above the old 0.06
composite term), meaning, fluency, style drift, burstiness and a soft-warning
penalty. Shipped weights live in `configs/rerank_weights.yaml`
(schema-validated); `configs/rerank.yaml` is the Groq evaluation profile
whose `rewrite.rerank` may override them per run. The same code is used by
the Groq path and the ablation below.

The Groq path generates up to N candidates per batch (prompt variants, not
transport tricks), caps N by paragraph length and remaining provider budget,
caches identical paragraphs, gates every candidate, then reranks. This path
is unit-tested but **not benchmarked**: the free-plan quota was unavailable.

The offline ablation (`python -m eval.ablation`) uses the local alternatives
engine, so it measures the reranker on real local candidates rather than a
simulated LLM. 78 dev rows (≤200 words): N=1 mean p(human) 0.813, N=3 0.888;
paired delta +0.075 with 95% CI [0.010, 0.155] (significant), hard violations
0, fact recall 0.999. Weight sweeps and the soft-warning trade-off are in
`docs/RERANK_ABLATION.md`. The Groq paragraph-level gain remains unmeasured
until quota returns.

## Edit levels and long-document latency (Phase 3)

`python -m eval.levels --config configs/baseline.yaml --limit 40` measures
every level 1-10 on the same dev rows: output-based restructured rate,
token-replacement substitution rate, burstiness CV, fact recall and the
meaning-damage curve, plus a monotonicity check (adjacent-level drops beyond
tolerance fail). On the 40-row local run monotonicity passes; meaning damage
rises from 0.0000 (level 1) to 0.0030 (levels 9-10) with hard-violation rate
at most 7.5%. Levels 9-10 are nevertheless **not shipped**: the Groq path is
unmeasured at those levels and level 10 showed no measurable change over
level 9. Details and the full table: `docs/LEVELS.md`.

`python -m eval.latency --provider local` times real rewrites of documents
assembled from the corpus at ~1k/3k/5k words (single samples at level 5:
1,009 words 1,484 ms; 3,010 words 4,343 ms; 4,996 words 6,923 ms, fact recall
0.990 at 5k). Only measured numbers are published; the harness never mocks
the provider, and `provider=groq` fails fast without a key (Groq latency is
unmeasured while the free-plan quota is unavailable).

## Fine-tuning gate (Phase 4)

`docs/FINETUNE_DECISION.md` is the Phase 4 gate analysis; its decision is
**NO-GO** for training or shipping now. The supporting artifact is
`python -m eval.finetune_data`, which builds meaning-safe SFT/preference
rows from reranker winners vs losers on dev rows only (local candidates,
zero hard violations, ≥0.98 fact recall when facts exist): 32 SFT examples
and 40 preference pairs from 22 prompts, 34 of them repository-fixture rows.
Labels are reranker proxy scores, not human preferences, and every row
carries its license basis and the no-user-data/consent basis. The decision
doc lists re-entry criteria (measured Groq plateau, larger human-checked
data, an independent meaning metric, approved compute, pre-registered
held-out ship gates); until they are met, do not train on this set and do
not judge any future model with the selecting proxy alone.

## Gate

`eval/gate.py` has two modes:

- **Absolute:** thresholds from the config (`gate.max_hard_violation_rate`,
  `gate.min_fact_recall`, `gate.max_error_rate`, ...). CI uses the 20-row
  smoke subset with `eval/data/smoke_baseline.json` as the reference.
- **Relative:** against a previous run, it fails when the hard-violation rate
  rises at all, fact recall drops more than 0.02, or soft/error/grammar
  metrics move past their configured allowance.

CI runs the smoke subset on every push and pull request. The smoke gate is a
regression alarm, not a quality benchmark; it is too small to prove quality.

## Reproducibility

Every `summary.json` records the run timestamp, config SHA-256, dataset
SHA-256, git SHA, seed, provider mode, provider availability and resolved
config. Deterministic seeds are set at process start. Local runs are
deterministic for the same dataset, config and engine code.

Git is not required on `PATH`: if `git` is unavailable, the SHA is read from
`.git/HEAD`; if that is unavailable, it is `unknown`, never fabricated.

## Adding a provider or adapter

- The benchmark must call the real provider. It must never install a fake
  transport or monkeypatch `groq.chat`. Unit tests may mock; the harness may
  not.
- `provider.mode=groq` fails fast when no key is configured. `auto` records
  the mode that actually ran.
- External detectors must be ToS-compliant, opt-in, and probability-based.
  Do not scrape a service that forbids it, and do not print a hard 0/100
  authorship verdict.

## Non-goals

- No claim that the internal proxy matches any commercial detector.
- No absolute authorship scores in either direction.
- No detector-evasion claims, no contradictory version claims, no
  unverified speed claims.
- No tuning on held-out rows.
