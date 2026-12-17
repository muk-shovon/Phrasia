# Phase 4 fine-tuning decision

## Decision: NO-GO for training or shipping in this phase

The Phase 4 gate is **not met**. No LoRA/SFT/DPO run was started, no model
was downloaded or installed, and no production code path was changed. What
was built is the gate evidence itself plus a meaning-safe preference-data
artifact (`eval/finetune_data.py` → `eval/data/finetune/`) so a future
attempt starts from measured data rather than assumptions.

This is a retrospective gate assessment against the criteria below, written
after seeing the numbers; it is not a pre-registration.

## Gate evidence

### 1. Has orchestration plateaued on the dev split? — Only one local knob has

Candidate-count scaling on the local alternatives pool is saturating:

| Step | Paired delta p(human) | 95% CI | Rows whose chosen text changed |
| --- | ---: | --- | ---: |
| N=2 vs N=1 | +0.052 | [0.000, 0.120] | 8 of 78 |
| N=3 vs N=2 | +0.022 | [0.000, 0.060] | 4 of 78 |
| N=3 vs N=1 | +0.075 | [0.010, 0.155] | 8 of 78 |

(N=3 vs N=2 recomputed from `runs/ablation/` with 5,000 bootstrap iterations;
the shipped report in `docs/RERANK_ABLATION.md` carries N=3/N=2 vs N=1.
Raising the `human_probability` weight 0.35 → 0.50 changed nothing.)

But that is not a system plateau:

- Only **33 of 78** dev rows have any meaning-safe alternative at all; 45
  have an empty pool. The paired sample behind the "gain" is tiny.
- The actual product provider path (Groq N-best) is **unmeasured** — the
  free-plan quota was unavailable for Phases 2-3, so there is no dev evidence
  that *that* orchestration has plateaued.
- Phase 3 levels are far from their ceilings (level 8 targeted 22% lexical
  substitution; measured 4.7%). Control headroom remains unexplored, and
  levels 9/10 being identical locally is a statement about the local engine,
  not about the LLM orchestration.

Verdict: **partial plateau signal in local candidate-count scaling; gate
criterion not met for the product path.**

### 2. Is there enough meaning-safe preference data? — No

`python -m eval.finetune_data` (local candidates only, dev rows ≤200 words,
reranker winners vs losers, zero hard violations required) measured:

| Quantity | Value |
| --- | ---: |
| Eligible dev rows | 78 (102 over the alternatives length limit skipped) |
| Rows with no candidates at all | 45 |
| Rows with ≥1 meaning-safe candidate (SFT examples) | 32 |
| Preference pairs (margin ≥1.0 composite point) | 40 |
| Distinct prompts behind those pairs | 22 |
| Pairs by provenance | 34 repository-fixture, 6 public-domain, 0 authored |
| Pairs by source type | 33 AI-fixture, 7 human |
| Winner margin (median) | 11.6 points |
| Pairs where the *winner* carries a soft warning | 19 of 40 |

40 pairs from 22 prompts — heavily skewed to short repository AI fixtures —
cannot support a credible LoRA/SFT or DPO run, and the labels are the
reranker's own proxy scores, not human preferences. Training on them would
optimize the same p(human) proxy that selection used, and the same proxy
would then "confirm" the improvement (circularity / Goodhart risk). The
held-out meaning metrics that could break the circle (embedding, NLI) are
currently disabled in the harness.

Verdict: **data quantity, representativeness and label independence all fail.**

### 3. Is there a valid held-out comparator? — Not for the base LLM

A current local-engine held-out baseline was measured for reference
(`runs/phase4_base_heldout/`, 40 rows): hard-violation rate 0.225, fact
recall 0.978, mean p(AI) 0.097 (source) → 0.051 (output). But that is the
deterministic fallback engine, not the orchestrated LLM. The base model in
the product is Groq behind prompt + fact gate + reranker; its held-out
numbers do not exist (quota), Groq models are not fine-tune targets, and
there is no self-hosted-model provider in the codebase to compare against.
The held-out split is also tiny for style metrics (2 AI rows of 40).

Verdict: **no same-harness comparator for "fine-tuned vs orchestrated base"
exists yet.**

### 4. Can training be run and evaluated credibly here? — No

- No NVIDIA GPU (`nvidia-smi` absent); CPU is an AMD Ryzen 7 8840HS with
  15.3 GB RAM and 34 GB free disk.
- No training stack installed in the project venv or system Python
  (`torch`, `transformers`, `peft`, `trl`, `datasets`, `accelerate` all
  missing). Installing a CPU stack to train a ≤3B model on 40 pairs would
  produce a toy run, not evidence — and heavy ML dependencies are
  deliberately not product dependencies (see the Phase 1 model card).
- No fine-tuning service credentials in the environment (no HF/OpenAI
  keys). A Groq inference key is configured via local settings, but the
  quota was exhausted in Phases 2-3 and those models cannot be fine-tuned.

Verdict: **no credible training/evaluation execution path in this
environment.** A future attempt needs an approved GPU/external runner and
isolated training dependencies.

## Licensing and privacy review (for the built dataset)

Builder-enforced: dev split only, known provenance only, local generation
only. Verified on the built files: every row is `split: dev`, every chosen
and rejected text has `hard_codes: []`, every pair margin ≥1.0.

| Source | Rows in corpus | License basis | In built pairs |
| --- | ---: | --- | ---: |
| Project Gutenberg (6 books, manifest-listed) | 180 | Public domain (US); PG redistribution terms apply to raw files — keep manifest attribution | 6 |
| Repository fixtures (`tests/fixtures/`, AI fixtures) | 32 | Project-owned under MIT (`LICENSE`) | 34 |
| Authored-to-spec rows | 8 | Project-owned under MIT | 0 |

Privacy: **no user data is included** — no user documents, saved texts, or
provider requests; candidates were generated locally (`use_groq=False`), so
no provider saw the text. Any future addition of user text requires explicit
consent, a new dataset version, consent/opt-out records, and a fresh review;
the current builder cannot ingest user text. Detector/guide third-party
adapted material (see `docs/THIRD_PARTY.md`) is not part of these rows.

## What would have to be true to proceed

Re-entry criteria (all required, recorded before any training):

1. **Orchestration plateau on the real path:** Groq N-best measured on dev
   with ≥100 paired rows showing the last increment's CI includes 0 (or a
   Groq held-out baseline exists and level/provider scaling is documented
   as flat). Local-only saturation is not sufficient.
2. **Data:** ≥500 paragraph prompts (or ≥2,000 sentence pairs from ≥300
   distinct prompts), all meaning-safe, provenance-balanced enough that no
   single fixture family dominates; ≥20% of pairs human spot-checked with
   reported agreement. Proxy-only labels are not sufficient for DPO claims.
3. **Independent meaning metric:** embedding/NLI adapter configured so the
   comparison is not judged by the selecting proxy alone.
4. **Compute and model license:** named GPU/external runner with budget;
   base model ≤3B with a permissive license (e.g. Apache-2.0/MIT), pinned
   revision hash recorded; training dependencies isolated from the product
   venv.
5. **Pre-registered ship gates** (same harness, held-out): paired p(human)
   improvement with CI > 0 and ≥ +0.03; fact recall ≥ base − 0.005; hard
   rate ≤ base; soft rate not significantly worse; latency/cost per 1k
   words within a budget fixed *before* the run (including a 5k smoke). The
   fine-tuned model may only ever run behind the existing fact gate as a
   candidate generator — never as an ungated direct-to-user path. If any
   gate fails, the adapter is discarded, not shipped.

## Artifacts

- Builder: `eval/finetune_data.py` (`python -m eval.finetune_data --force`
  to regenerate); tests in `tests/test_finetune_data.py`.
- Data: `eval/data/finetune/sft.v1.jsonl` (32), `preferences.v1.jsonl` (40),
  `summary.json` (counts, license/privacy bases, caveats).
- Evidence: `docs/RERANK_ABLATION.md` + `runs/ablation/`, `docs/LEVELS.md` +
  `runs/levels/`, `runs/latency/`, `runs/phase4_base_heldout/`.

Fine-tuning remains a possible future lever, but on today's evidence it
would be training on 40 proxy-labelled fixture pairs, judged by the same
proxy, with no GPU and no valid base-model comparator. That run should not
happen.

## Update (2026-12-17): public-domain training books and in-process pure-Python ML

Nine additional US public-domain books were added to `TRAINING_BOOKS` in
`eval/build_dataset.py` (fetched by `python -m scripts.fetch_training_corpus`
into git-ignored `data/corpus/books/`) for local corpus work. They do not
change the transformer fine-tuning decision: there is still no GPU, no allowed
transformer/ML dependency stack in the product venv, no independent meaning
metric, and the frozen eval set is unchanged.

What did ship is a **pure-Python statistical model**, not a generative LLM:
`backend/engine/train.py` trains a pruned trigram language model (12,000-word
vocabulary) and a standardized logistic-regression naturalness classifier
using only the standard library, from 15 public-domain books split by book
into 12 train books and 3 held-out books, with 50 Wikipedia article extracts
as extra training text. The deterministic artifact
`backend/engine/data/ml_model.json.gz` is about 1.1 MB and loads in-process
via `backend/engine/ml.py`. It scores and selects safe rule/skill candidates
against the source; it cannot generate free-form prose. Held-out book-sentence
metrics (accuracy 0.8217, AUROC 0.9330, LM held-out perplexity 1245.31) are
reported as sentence-scoring metrics only, not rewrite quality. The model is
not trained on user text or the frozen v1 eval rows. The former external
Ollama/LM Studio endpoint path (`local_llm.py`, `offline_ml_*` settings) was
removed; legacy stored `offline` engine mode normalizes to `ml`.
