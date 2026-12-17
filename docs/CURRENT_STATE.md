# Current state (discovery snapshot)

Branch: `logics` (created from `main` at `12a4cb3`). Nothing committed, merged or
pushed. This document describes the code as it exists now, before the five gaps
are implemented. Line references are to this working tree.

## 1. What Phrasia is today

Phrasia is a local-first English rewriting editor with two rewrite paths:

1. **Local deterministic engine** (`backend/engine/`) — always runs. Rules,
   structural operations, a per-sentence ranker, validators and a fact ledger.
   No network, deterministic for the same input and variation seed.
2. **Groq creative pass** (`backend/core/ai.py`, `backend/core/groq.py`) —
   optional, only when a key is configured. Phrasia masks protected spans,
   sends paragraphs to Groq, validates every returned paragraph locally,
   repairs failures, ranks candidates, and falls back per paragraph.

Phrasia is **not yet a working humanizer** in the product sense: the local path
can leave sentences unchanged by design, and the Groq path currently fails
closed with a 422 when the provider cap or a coverage check stops it. The
meaning-safety layers are real; the output-quality and latency path still needs
work.

## 2. Repository map

| Area | Files |
| --- | --- |
| App / routing | `backend/main.py`, `backend/api/*.py` |
| Rewrite orchestration | `backend/core/humanizer.py`, `backend/core/ai.py` |
| Groq transport / pacing | `backend/core/groq.py` |
| Local rewrite engine | `backend/engine/humanize.py`, `engine/rules.py`, `engine/operations/*`, `engine/ranker.py`, `engine/plan.py` |
| Safety / analysis | `backend/core/fact_ledger.py`, `backend/engine/validators.py`, `backend/engine/meaning.py`, `backend/engine/protect.py`, `backend/core/quality.py` |
| Pattern scan / signal | `backend/engine/skill/scan.py`, `backend/engine/data/ai_patterns.json`, `backend/engine/proxy.py`, `backend/core/detector.py` |
| Persistence | `backend/db/repository.py`, `data/phrasia.db` (gitignored) |
| Frontend | `frontend/src/*.ts`, `frontend/src/pages/*.ts` |
| Evaluation | `backend/engine/eval.py`, `backend/engine/tune.py`, `tests/test_eval.py` |
| Tests / fixtures | `tests/*.py`, `tests/fixtures/` |

## 3. Pipeline stages

### 3.1 Request entry

- `POST /api/humanize` (synchronous) and `POST /api/humanize/jobs` (queued) share
  `routes_humanize._run_humanize` (`backend/api/routes_humanize.py:48`).
- `POST /api/humanize/sentence` refreshes one sentence with the local engine only
  and caps the input at 200 words (`humanizer.humanize_sentence`,
  `backend/core/humanizer.py:406`).
- `POST /api/humanize/alternatives` is a separate on-demand option card
  (`backend/core/alternatives.py`); it is not part of the main rewrite path.
- Every router depends on `require_owner` (`backend/api/deps.py`). With
  `PHRASIA_AUTH_TOKEN` set, a matching bearer token is required. There is no
  per-user identity: `owner_id` is always `"default"`
  (`routes_humanize.py:105,111`; DB defaults in `backend/db/repository.py:20,39`).

### 3.2 `humanizer.humanize` (orchestrator)

`backend/core/humanizer.py:155`:

1. Reject empty text and text above `MAX_WORDS_PER_REQUEST`
   (`humanizer.py:170-176`).
2. Normalize purpose / register / strength and map them to the local tone and
   strength (`humanizer.py:179-183`).
3. Run the local engine over the **whole text** first
   (`engine.rewrite(...)`, `humanizer.py:185-197`). This is the baseline and the
   fallback.
4. If Groq is not configured, return the local result with `meta.ai_mode = "rule"`.
5. If Groq is configured, call `ai.rewrite_document(...)` with the local engine as
   the per-paragraph fallback (`humanizer.py:215-243`).
6. Build public records, alignment, report, audit and `meta`. Then, when Groq was
   attempted, run the hard aggregate coverage gate over every paragraph
   (`humanizer.py:351-394`). A failed gate raises `ValueError`, which the API maps
   to HTTP 422 (`routes_humanize.py:69-70`).

### 3.3 Groq document rewrite (`ai.rewrite_document`)

`backend/core/ai.py:1457`:

1. Split the document into paragraphs while preserving non-prose chunks
   (`paragraph_parts`). Engine-only paragraphs are handled locally and never sent
   to Groq.
2. Group work into batches of at most `_BATCH_CHARS = 7000` characters
   (`ai.py:879,1014`).
3. Mask protected spans (numbers, names, quotes, URLs, code, citations, locked
   keywords) into `[PHRASIA_PROTECT_n]` placeholders before sending
   (`_mask_paragraph`). Restore and verify afterwards (`_restore_paragraph`).
4. Parse the tagged `<p>...</p>` reply (`_parse_tagged`). A wrong paragraph count
   falls back to one call per paragraph.
5. For each paragraph, accept only if:
   - `_strict_accept` passes → `_accept_paragraph` → `validate_candidate`
     (anchors, names, numbers, protected spans, exact actions, fact ledger hard
     issues, voice, length) and no eligible sentence is copied verbatim;
   - `_overedit_hint` is `None` (over-edit score at or below the repair limit);
   - `_final_audit_hint` is `None` (final audit: hard facts, fluency, unsupported
     additions, coverage).
6. Failed paragraphs get up to **two repair rounds** with the compact prompt and
   named failure hints (`ai.py:1596-1648`).
7. Still-failing paragraphs go through the leftover path
   (`ai.py:1649-1751`):
   - free candidates first: sentence assembly from tried replies, merged anchor
     repair, best anchor candidate;
   - only if none passes the final gate, one sentence-level Groq call
     (`_rewrite_leftovers`);
   - then rank every candidate that survived the hard gate plus the local
     fallback (`_rank_pool`);
   - if neither the best AI candidate nor the local fallback passes the final
     gate, one whole-paragraph regeneration with the coverage failure named;
   - otherwise fall back to the local paragraph and record the reason.
8. Return the rebuilt document, `ai_done`, fallback paragraph indexes and fallback
   reasons.

### 3.4 Local engine (`engine.rewrite` → `_rewrite_offline`)

`backend/engine/humanize.py:464`:

1. Clean invisible characters, then run the skill prepass
   (`apply_skill`) over assembled blocks. If the prepass touches a protected span,
   the untouched source is used instead (`humanize.py:484-492`).
2. Parse blocks and sentences, then for each sentence:
   - generate local rule candidates, up to 3 accepted per sentence
     (`humanize.py:589-622`);
   - validate each with `validators.validate`, `meaning.check`, protected-span
     restoration and “introduces a tell” checks;
   - score candidates with the local ranker and keep the best
     (`humanize.py:627-649`);
   - apply one structural operation (`_apply_structural`), e.g. split, merge,
     fronted adverbial, appositive, participial, triad reshape
     (`humanize.py:653-667`);
   - fall back to the unchanged sentence if the structural result fails the
     post-check (`humanize.py:685-702`).
3. Assemble the first text, then run a targeted second pass on surviving tells
   (`_targeted_second_pass`, `humanize.py:735`).
4. Produce records, report, audit and proxy scores.
5. Local mode deliberately leaves a sentence unchanged when no safe rewrite wins.
   The hard changed-coverage gate is **only applied when Groq was attempted**
   (`humanizer.py:351`).

## 4. Where candidates are generated

| Source | Location | Notes |
| --- | --- | --- |
| Local rules | `engine/humanize.py:589-622` | Up to 3 accepted candidates per sentence from `rules.available(...)`. |
| Local structural ops | `engine/humanize.py:653`, `_apply_structural` around `:422-462` | Split, merge, fronted adverbial, appositive, participial, triad reshape. |
| Local second pass | `engine/humanize.py:735` → `_targeted_second_pass` | Targets surviving tells only. |
| Skill prepass | `engine/humanize.py:486` → `engine/skill/apply.py` | Surface-level pattern edits; discarded if protected spans change. |
| Groq batch | `ai.py:1495-1521` | One call for several paragraphs, tagged reply. |
| Groq single fallback | `ai.py:1536-1572` | One call per paragraph when the batch reply is malformed. |
| Groq repairs | `ai.py:1596-1648` | Up to two rounds, compact prompt, failure hints. |
| Groq leftovers | `ai.py:1096` (`_rewrite_leftovers`) | Sentence-level call, spliced back into the paragraph. |
| Groq final regeneration | `ai.py:1698-1729` | One last whole-paragraph attempt with the coverage hint. |
| Local fallback candidate | `ai.py:1691` (`fallback(source)`) | Always competes in the pool when Groq is attempted. |
| On-demand alternatives | `backend/core/alternatives.py` | Separate endpoint, not the main path. |

## 5. Where scoring and reranking happen

### 5.1 Local per-sentence ranker

`backend/engine/ranker.py:106` computes a weighted score from features in
`ranker.features`:

| Feature | Weight (`engine/data/ranker.json`) |
| --- | --- |
| `structural_distance` (negative excess) | 1.2 |
| `rhythm_fit` | 0.8 |
| `pattern_reduction` | **2.5** |
| `length_window` | 0.8 |
| `rule_risk` | 1.5 |
| `repeated_opening` | 1.0 |
| `fluency` | 0.0 |
| `status_bonus` | 0.3 |

Risk penalties: low 0.0, medium 0.35, high 0.6. Weights are hand-set; the file
says no labeled training data is shipped and held-out accuracy is unmeasured.
`engine/tune.py` can tune them on `remote_work.txt` and `bullets.txt` only.

### 5.2 Candidate pool ranking

`ai._rank_pool` (`ai.py:1387`) prefilters AI candidates with
`_anchor_checks_ok` and `_coverage_unchanged`, then calls
`quality.rank` (`quality.py:513`).

`quality.rank_key` (`quality.py:471`) is the ordered ladder, lower is better:

1. protected-span safety;
2. no unchanged sentence;
3. no fluency break;
4. no unsupported new details;
5. not cosmetic-only;
6. meaning score (descending);
7. grammar score;
8. naturalness score;
9. context/style fit;
10. distance from the strength's target change;
11. over-edit score (ascending);
12. **AI-pattern score (ascending)**;
13. provider (`ai` before `local`);
14. length fit;
15. soft fact warnings;
16. unchanged count;
17. candidate text.

### 5.3 Composite score

`quality.composite_score` (`quality.py:443`) is 0–100:

```text
meaning       0.30
naturalness   0.26
grammar       0.16
structure     0.06
style fit     0.08
(100 - ai_pattern) 0.06
(100 - over_edit)  0.08
```

So the **AI-pattern term is 0.06** in the composite, as reported. However,
“AI-pattern weight” is not only 0.06 in the system:

- the local ranker's `pattern_reduction` weight is **2.5**, the largest single
  local feature;
- `engine/proxy.py` has its own macro/sentence/micro weights in
  `engine/assets/weights.json` (hand-set);
- `quality._ai_pattern_score` is a scan density (`tells / words * 12`), not the
  same number as the proxy's 0–100 score.

Any tuning work must state which of these three is being changed.

## 6. Validation and safety gates

| Gate | Location | What it enforces |
| --- | --- | --- |
| `validators.validate` | `backend/engine/validators.py` | Content retention, length window, fragments, fluency, grammar regression, protected spans. |
| `validators.fluency_breaks` | `validators.py` | `plus_list_insertion`, `broken_coordination`, `fragment_sentence`, `grammar_regression`. |
| `meaning.check` | `backend/engine/meaning.py` | Token/meaning preservation for local candidates. |
| `fact_ledger.compare_fact_ledgers` | `backend/core/fact_ledger.py` | Numbers/dates, names, URLs, quotes/citations/code, negations, quantifiers, modals, actions, order, roles, added/dropped content. Hard issues reject. |
| `validate_candidate` | `ai.py:684` | Anchors + voice + length for AI candidates. |
| `_strict_accept` | `ai.py:1058` | Full changed coverage; identical paragraph accepted only when it has no eligible prose sentence. |
| `cosmetic_only` | `quality.py:73` | Rejects connector insertion, single synonym swaps, deletion-only and punctuation-only edits unless a pattern tell is reduced. |
| `final_changed_gate` | `ai.py:469` | Every eligible prose sentence genuinely changed + no fluency break + no hard fact issue. |
| Aggregate gate | `humanizer.py:351-394` | Runs the final gate per paragraph; a failed aggregate becomes HTTP 422. |

Eligibility (`_eligible_source_sentences`, `ai.py:411`): a prose sentence with
**at least 4 words outside protected spans**, excluding headings and list items.
Note: the older `unchanged_sentences()` helper (`ai.py:397`) still uses a
5-word floor; it is used for hints and anchor fallback, not for the final gate.

## 7. Where limits are enforced

| Limit | Value | Location |
| --- | --- | --- |
| Words per request | 5,000 (Phase 3; was 1,500) | `backend/config.py` `MAX_WORDS_PER_REQUEST`; enforced in `humanizer.humanize` |
| Characters per request | 200,000 | `backend/config.py:12`; Pydantic schemas (`backend/api/schemas.py:12`) |
| Upload size | 20 MB | `backend/config.py:13` |
| Job workers | 2 (default) | `backend/api/jobs.py:24`, env `PHRASIA_MAX_WORKERS` |
| Active jobs | 8 (default) | `jobs.py:26`, env `PHRASIA_MAX_ACTIVE_JOBS` |
| Stored jobs | 40 | `jobs.py:23` |
| Job TTL | 900 s | `jobs.py:22` |
| Groq batch size | 7,000 chars | `ai.py:879` |
| Re-humanize one sentence | 200 words | `humanizer.py:417` |
| Groq limits | per-model RPM/TPM/daily cap | `backend/core/groq.py` reads provider headers, paces or blocks, and fails fast on the free-plan daily cap |

The 5,000-word cap is checked **after** the character-level schema cap and before
any rewriting. Growing the body between those checks is not possible through the
current API.

## 8. Pattern highlighter and heuristic 0–100 score

- Catalog: `backend/engine/data/ai_patterns.json` — 78 entries in sections 1–28.
- Scanner: `backend/engine/skill/scan.py` (gated tells, context exclusions,
  protected/title handling, survivors).
- Highlighter endpoint: `POST /api/detector/check` →
  `backend/core/detector.py:analyze` returns a disclaimer, word count, total
  matches and grouped patterns. It does **not** return an authorship verdict.
- UI: `frontend/src/pages/detector.ts` (“Style Signal”) shows highlights and the
  disclaimer, no hard 0/100 verdict.
- Heuristic score: `backend/engine/proxy.py:133` computes a 0–100
  macro/sentence/micro score (0.45/0.35/0.20). It is surfaced in
  `meta.proxy_before` / `meta.proxy_after` and displayed in the Humanize report as
  `Local pattern signal (not a commercial detector score): X to Y`
  (`frontend/src/pages/humanize.ts:647-651`).
- Calibration: `backend/engine/calibration.py` is a manual SQLite log; it never
  scales the proxy to an external detector percentage.

**Principle 3 gap:** the current UI shows two raw 0–100 numbers without a
probability, a confidence/uncertainty band, or a false-positive note. The wording
already avoids a hard verdict and avoids “undetectable” claims, but the
probability/confidence presentation does not exist yet.

## 9. Metrics and evaluation

| Piece | What it does |
| --- | --- |
| `backend/engine/eval.py` | Runs `engine.rewrite` over every `tests/fixtures/*.txt`; reports restructured/lexical/unchanged counts, mean similarity, banned-word leftovers, rhythm, validator rejections, grammar flags, meaning failures, per-section skill counts and runtime. |
| `tests/test_eval.py` | Asserts all fixtures have zero meaning failures, grammar flags, banned leftovers and validator rejections; asserts determinism and section counts. |
| `backend/engine/tune.py` | Coordinate-descent tuner over two fixtures; writes `ranker.json`. |
| `backend/engine/train.py` | Builds the local n-gram language-model counts used by `ranker.fluency`. |
| `scripts/build_assets/` | Rebuilds engine data assets. |

There is **no real-provider benchmark harness** in the repository. Every
automated check either uses the local engine or mocks Groq. Principle 4
(“benchmark harness must call the real provider and be separate from unit
tests”) is therefore not yet satisfied; it needs a new, opt-in harness.

## 10. Where Groq is mocked

| Test area | Mechanism |
| --- | --- |
| `tests/test_groq_mode.py:32` | `_install_fake` monkeypatches `groq._urlopen` with scripted `200`/`429` responses, header snapshots and reply bodies. |
| `tests/test_groq_settings.py` | Settings/key handling with fake provider responses. |
| `tests/test_final_gate.py` | Patches `ai_engine.rewrite_document` or `groq.configured` to exercise gate and job-error paths. |
| `tests/test_ai_mode.py` | Passes a fake `chat_fn` into `ai.rewrite_paragraphs` / `rewrite_document`. |
| `tests/conftest.py:10-14` | Removes all provider API keys from the test environment. |
| `tests/test_no_network.py` | Blocks sockets and `urlopen`; asserts the local engine never opens a connection. |

The test suite never contacts Groq. This is correct for unit tests, but it means
no automated number currently measures real Groq rewrite quality.

## 11. Fixtures

`tests/fixtures/` contains 27 files:

- 22 `.txt` fixtures (`academic`, `bullets`, `business`, `casual`, `lists`,
  `marketing`, `professional`, `protected`, `punctuation`, `remote_work`,
  `storytelling`, `unicode`, plus `ai_sample_01..10`);
- 5 `.json` fixtures (`ai_fixtures.json`, `ai_samples_before.json`,
  `cow_regression.json`, `phase6_order_cases.json`, `skill_cases.json`).

`engine/eval.py` evaluates the 22 `.txt` files and `skill_cases.json`. The other
JSON files are used by targeted tests.

## 12. Assumptions I could not verify

These are documented instead of guessed silently. None blocks this discovery
step; the first one blocks implementation of the five gaps.

1. **The five gaps themselves.** Section 0 said “close the five gaps below”, but
   the gap list never arrived in the conversation. I did not invent five gaps.
   This is the one blocking unknown.
2. **“AI-pattern weight currently 0.06”** is verified for
   `quality.composite_score`. It is not the only pattern weight: the local
   ranker's `pattern_reduction` is 2.5, and the proxy has separate macro /
   sentence / micro weights. Default interpretation: the 0.06 refers to the
   composite term, and any eval change must report all three.
3. **“fixtures (27)”** matches 27 files, but only 22 `.txt` + `skill_cases.json`
   feed the aggregate eval. Default: keep the existing fixture set and add new
   benchmark cases separately.
4. **“job queue (in-memory, 2 workers)”** is the default, not hard-coded:
   `PHRASIA_MAX_WORKERS` and `PHRASIA_MAX_ACTIVE_JOBS` can change it. Default:
   document the defaults and treat them as configuration.
5. **“auth (shared bearer token, owner_id='default')”** is correct. There is no
   per-user isolation and no token-derived identity. Default: do not add
   multi-user semantics in this series.
6. **Word cap** is enforced in `humanizer.humanize`, not in the job layer or
   the schema (the schema caps characters). Phase 3 raised it to 5,000 with
   chunking. Default: keep the single enforcement point.
7. **Real-provider evaluation.** No Groq key/quota is guaranteed in CI, and the
   current free-plan quota is exhausted from manual testing. Default for the
   future harness: opt-in via environment/key, skip cleanly when unavailable,
   never run inside `pytest -q` by default.
8. **What “AI detector” means in the UI.** No commercial detector is integrated.
   The existing Style Signal page is a pattern highlighter, not a detector score.
   Default: keep that separation and never label the proxy as a detector verdict.
9. **Current rewrite quality.** Manual probes showed the Groq path can produce a
   full 11/11 changed paragraph, but recent live runs failed on the free-plan
   daily cap. Default: treat prior successful manual runs as anecdotal until the
   new benchmark harness records before/after numbers.
10. **`meta.mode`** remains `"offline"` even on the Groq path; `meta.ai_mode` is
    the provider indicator. Default: keep `mode` for engine mode and use
    `ai_mode` / `groq_models` for provider attribution.

## 13. Known risks visible in the current code

- The changed-coverage gate is strict and applies whenever Groq is configured —
  including when Groq failed and the local fallback is the only output. That is
  honest but currently produces 422s on free-plan exhaustion.
- The free-plan TPM budget (8,000) cannot fit many calls per document, so latency
  is dominated by pacing. The daily request cap fails fast now, but a
  multi-paragraph document can still wait on token windows.
- `ranker.json` weights and proxy weights are hand-set with no held-out accuracy
  number. Any future “improvement” claim must be backed by the new benchmark.
- The local engine's unchanged sentences are intentional in local mode but look
  like failure to a user who expects every sentence to change. The Groq path has
  the hard gate; the local-only path does not.

## 14. Evaluation harness (Phase 0, baseline commit `7268331`)

- `eval/` is a separate package from `pytest`. The versioned dataset is
  `eval/data/prompts.v1.jsonl` (220 rows, 65,540 word tokens; 200 human controls,
  20 AI inputs; 180 dev / 40 held-out). It is rebuilt only with
  `python -m eval.build_dataset` (Gutenberg cache is git-ignored).
- The harness runs the real `humanizer.humanize` path. `provider.mode=local`
  forces `PHRASIA_GROQ=off`; `provider.mode=groq` refuses to start without a
  key; `auto` records the mode that actually ran. No provider is mocked.
- Commands: `python -m eval.run --config configs/baseline.yaml --out runs/baseline`,
  `python -m eval.compare <before> <after>`, and
  `python -m eval.gate --config configs/smoke.yaml --current runs/smoke
  --baseline eval/data/smoke_baseline.json`.
- Reports store config SHA-256, dataset SHA-256, git SHA, seed, provider
  availability and the resolved config. `--resume` is guarded by config and
  dataset hashes; `--reuse` rebuilds a report from existing `results.jsonl`.
- CI runs the 20-prompt dev-only smoke subset and the regression gate. The
  smoke reference is `eval/data/smoke_baseline.json`; held-out rows never
  enter the smoke gate.
- Baseline (local deterministic engine, current code): hard-violation rate
  0.259, soft 0.446, fact recall 0.983, fact precision 0.985, proxy pass 0.527,
  unchanged 0.064, changed sentence share 0.404, grammar delta -0.073,
  p50 425 ms, p95 2,409 ms, 0 errors. AI inputs have 0 hard violations; all 57
  affected rows are human controls.
- Findings from the baseline, recorded not hidden: the local engine edits
  inside quoted passages (`changed_quote` 46), drops negations/quantifiers in
  9/7 long political rows, and over-splits content (`content_dropped` 68,
  `added_claim` 48). One `missing_name` was a ledger false positive on a
  possessive written with a curly apostrophe; `fact_ledger` now accepts the
  possessive form and `tests/test_fact_ledger.py` pins it.
- Groq baseline is still blocked by the free-plan daily cap. `configs/groq.yaml`
  is ready; token/cost metrics stay null until usage is reported and pricing
  is configured for a pinned model.

## 15. Calibrated style signal (Phase 1, baseline commit `7268331`)

- `backend/detector/` is the detector package: `base.py` (interface types),
  `calibration.py` (isotonic PAV, bootstrap band, AUROC/AUPRC/ECE/Brier/Wilson),
  `model.py` (window aggregation, per-sentence signals, headline wording) and
  `fit.py` (dev-only fitting and the reliability SVG).
- Backbone: the existing `backend/engine/proxy.py` pattern engine. No
  transformer is loaded; `Backbone` is the protocol for a future one. The
  output never claims a transformer.
- Calibration artifact: `backend/detector/data/calibration.v1.json` (311 dev
  windows, 18 AI). Fitted only on `split: dev`; held-out is read only by the
  eval harness. Probabilities are clamped to 1-99%.
- API: `POST /api/detector/check` now also returns `style_signal` with
  `p_ai`, `p_human`, `confidence`, `uncertainty_band`, `per_sentence`,
  `model_version`, `windows`, `headline`, `note`. The UI shows the calibrated
  number, band, confidence level and model version, plus pattern highlights.
- Eval integration: each result row stores `source_style_signal` and
  `output_style_signal`; `summary.json.style_signal` carries AUROC/AUPRC/ECE/
  Brier with bootstrap CIs, per-split blocks, FPR by human group and AI
  recall. `eval/data/smoke_baseline.json` was regenerated.
- Current numbers (full 220-row run, threshold 0.5): AUROC 0.983 [0.966,
  0.996], AUPRC 0.959, ECE 0.015 [0.011, 0.040], Brier 0.028, AI recall 0.85,
  natural-human FPR 0.026 (5/192). Held-out (40 rows, 2 AI): AUROC 0.974,
  ECE 0.047. The CI smoke subset has ECE 0.114 and is not a calibration
  benchmark.
- Proposed ECE target: <= 0.05 (10 equal-frequency bins). Met on CV, full run
  and held-out point estimate; not met on the 20-row smoke subset.
- FPR on casual human text: n=1, 0/1 flagged (95% CI [0, 0.79]). FPR on
  non-native human text: not estimable, the corpus has no natural L2 rows.
  The 8 authored-to-spec rows are tagged `provenance: authored_to_spec` and
  reported separately; they are not natural human text.

## 16. N-best + reranking (Phase 2, baseline commit `7268331`)

- `backend/core/rerank.py` is the single reranker: hard fact violations filter
  candidates (never a weighted term), then a weighted score uses calibrated
  human probability (default 0.35), meaning, fluency, style drift, burstiness
  and a soft-warning penalty. Shipped weights live in
  `configs/rerank_weights.yaml` (schema-validated); eval runs may override
  them per configuration (`configs/rerank.yaml`).
- `ai.rewrite_document` accepts `n_candidates`, `rerank_weights` and
  `max_provider_calls`. Extra rounds use prompt variations, are capped by
  paragraph length (1 below 80 words, 2 below 300, then N) and by the budget,
  and every extra candidate still passes the strict gate before reranking.
  Identical paragraphs are rewritten once (`cached_paragraphs` stat).
- `humanize` exposes the same parameters for the eval harness; the public API
  does not. Local N-best runs the deterministic engine once per variation and
  reranks with the same weights.
- `_rank_pool` applies the weighted reranker only to candidates that already
  pass the first five safety terms of the existing ladder (protected spans,
  unchanged, fluency breaks, unsupported details, cosmetic-only).
- Offline ablation (`python -m eval.ablation`, local alternatives engine, dev
  rows <=200 words, n=78): N=1 p(human) 0.813, N=2 0.866, N=3 0.888; N=3 vs
  N=1 delta +0.075, 95% CI [0.010, 0.155] (significant); hard violations 0;
  fact recall 0.999. The weight sweep is in `docs/RERANK_ABLATION.md`; the
  default 0.35 is significant but has one more soft warning than N=1 (22 vs
  21), while 0.20 has fewer soft warnings (19) but a non-significant gain.
- The Groq paragraph-level N-best gain is NOT measured: the free-plan quota
  was exhausted. The code path is covered by unit tests with fake transports
  only; the benchmark does not mock it.

## 17. Levels, 5k chunking, durable jobs + SSE (Phase 3, baseline commit `7268331`)

- `configs/levels.yaml` + `backend/levels.py`: levels 1-10 with explicit
  targets (restructure ceiling, lexical rate, clause reordering, burstiness
  CV, forbidden transformations, rule/operation allowlists, meaning
  thresholds). The local engine enforces allowlists and a deterministic
  per-sentence budget; the Groq prompt gets the same numbers. Legacy
  strengths map light->2, standard->5, deep->8. `GET /api/levels` lists
  shipped levels only.
- Measured (`python -m eval.levels`, local, 40 dev rows): monotonic change
  passes; meaning damage 0.0000 -> 0.0030 from level 1 to 9/10; hard rate
  <= 7.5%. Levels 1-8 shipped; 9-10 withheld (Groq path unmeasured; level 10
  indistinguishable from 9 locally). `humanize(level=9)` is refused unless
  `allow_unshipped_level=True`.
- Cap raised to 5,000 words. `backend/core/chunking.py` splits at paragraph
  boundaries (sentence-split for oversized paragraphs), carries the previous
  paragraph as read-only context, and shares one `DocumentLedger` (names,
  numbers, protected facts) across chunks as locked keywords.
- Jobs are durable in SQLite (`job_queue`/`job_events`): workers
  (`PHRASIA_MAX_WORKERS`, default 2), active cap 8 (429 beyond), attempts
  (`PHRASIA_JOB_ATTEMPTS`, default 3), `Idempotency-Key` dedupe, and
  `DELETE /api/humanize/jobs/{id}` cancellation. Startup requeues `running`
  rows left by a stopped process.
- SSE: `GET /api/humanize/jobs/{id}/events` replays the append-only event
  log; `Last-Event-ID` resumes without duplicates. The UI streams partial
  chunk output and falls back to polling. Coverage: `tests/test_levels.py`,
  `tests/test_phase3_jobs.py`.
- Measured local latency (`python -m eval.latency`, level 5, single
  samples): 1,009 words 1,484 ms; 3,010 words 4,343 ms (3 chunks); 4,996
  words 6,923 ms (6 chunks, fact recall 0.990). Groq latency unmeasured
  (quota). See `docs/LEVELS.md`.

## 18. Fine-tuning gate (Phase 4, baseline commit `7268331`)

- Decision: **NO-GO** (`docs/FINETUNE_DECISION.md`). No training run, no
  model download, no production change.
- Plateau evidence is local-only: N=3 vs N=2 +0.022 (95% CI includes 0,
  4/78 rows change) and weight 0.35→0.50 identical, but N=3 vs N=1 remains
  significant (+0.075), 45/78 dev rows have no candidate pool, the Groq
  path is unmeasured, and Phase 3 levels sit far below their ceilings.
- Preference data built by `eval/finetune_data.py` (dev only, local
  candidates, hard-free): 32 SFT examples, 40 pairs / 22 prompts (34
  repository-fixture, 6 public-domain; 19/40 winners carry a soft warning).
  Labels are reranker proxy scores — training and judging with p(human)
  would be circular; embedding/NLI meaning adapters are still disabled.
- Licensing/privacy: public-domain Gutenberg + MIT project-owned fixtures/
  authored rows only; no user data (consent basis recorded per row).
- No execution path here: no GPU, no torch/transformers/peft/trl installed,
  no training-service credentials; Groq is inference-only with exhausted
  quota. Held-out local baseline measured for reference
  (`runs/phase4_base_heldout/`): hard 0.225, fact recall 0.978.
- Re-entry requires a measured Groq plateau, ≥500 human-spot-checked
  prompts, an independent meaning metric, approved compute with a pinned
  permissively-licensed base model, and pre-registered held-out ship gates.

## 19. SaaS operating layer (Phase 5, baseline commit `7268331`)

- Auth (`backend/auth.py`, `backend/api/deps.py`): modes local/token/jwt/oidc
  via `PHRASIA_AUTH_MODE` (read per request). JWT mode: PBKDF2 password
  hashes, HS256 access tokens (15 min), opaque refresh tokens stored as
  SHA-256 hashes with rotation/revocation, httpOnly cookies. OIDC mode:
  authorization-code flow + RS256 verification against JWKS (pure-Python
  RSA check). The shared `default` owner is removed; legacy rows migrate to
  `PHRASIA_LOCAL_OWNER_ID` (default `local-user`) in `init_db`. All owned
  tables (documents, references, analyses, feedback, calibration, jobs) are
  owner-scoped; cross-user access is 404. Settings are per-user in the DB
  for hosted accounts (Groq key encrypted at rest, applied via a contextvar
  override in `groq.py`); local/token keep the settings file.
- Quotas (`configs/plans.yaml`, `backend/plans.py`): free/pro/team daily +
  monthly word limits consumed atomically (`consume_words`, one immediate
  transaction) at `/humanize` and `/humanize/jobs` submission; idempotent
  resubmission does not double-charge. 429 `quota_exceeded` carries
  `reset_at`, plan, usage/limits, and `Retry-After`.
- Billing (`backend/billing.py`): Stripe REST via httpx (no SDK dependency),
  checkout + portal sessions, price ids from env. Webhook: Stripe HMAC
  verification (300s tolerance), atomic event-id claim in
  `webhook_events` (duplicates acknowledged; failed applies release the
  claim for retry), subscription/plan/dunning updates (`past_due` grace
  `PHRASIA_DUNNING_GRACE_DAYS`, default 3, then Free).
- Abuse: per-IP rate limit (`PHRASIA_RATE_LIMIT_PER_MINUTE`, default 600)
  plus auth-endpoint buckets, DB-backed fixed windows; body cap
  (`PHRASIA_MAX_BODY_BYTES`); `backend/core/policy.py` prompt-injection/
  content screening on humanize surfaces (422 `policy_violation`, narrow
  high-confidence patterns); metadata-only `audit_events` for auth, quota,
  policy, billing, job, consent, and deletion actions.
- Observability (`backend/observability.py`, middleware in `main.py`):
  JSON logs with request ids, `request_logs`/`error_events`, admin
  `/api/ops/metrics` (latency p50/p95, queue depth, fallback/violation
  rates, cost/request only when pricing env is set), per-hour deduped alert
  rules, optional OTLP tracing via `PHRASIA_OTLP_ENDPOINT`.
- Privacy: retention purge at startup (`PHRASIA_RETENTION_DAYS`, default
  90), `GET /api/account/privacy`, `DELETE /api/account` (data + user row
  for hosted accounts), training consent opt-in only (hosted example-pair
  saving requires it; Phase 4 builder still excludes user data entirely).
- `run.py` refuses non-loopback binds unless a hosted mode is configured.
  Frontend: cookie credentials, Account card in Settings (sign-in/register,
  plan/usage, checkout/portal, consent, deletion). Docs:
  `docs/SAAS_OPERATIONS.md`. Tests: `tests/test_saas_layer.py` (14).

## 20. Cross-cutting hardening (baseline commit `7268331`)

- Config over code: `configs/models.yaml` + `backend/model_config.py`
  (Groq chain, schema-validated, `GROQ_MODEL`/`PHRASIA_GROQ_MODELS`
  overrides) and `configs/rerank_weights.yaml` +
  `backend/core/rerank.py:load_weights` (exactly six components, each
  0..1, positive total; values unchanged). `backend/plans.py` now
  schema-validates plans (free required, integer quotas, monthly >= daily,
  per-request cap <= product cap). `eval/config.py:_validate` covers run
  level/seed/limit, rewrite candidates and rerank weights, metric
  thresholds, pricing, and gate ranges. Levels were already validated.
- Fact-ledger property tests (`tests/test_fact_ledger_properties.py`):
  seeded generators assert identity/reorder cleanliness and hard detection
  for number/date/name/negation/quantifier/modal/quote/URL/code mutations.
  They caught a real bug: month-year dates ("March 2024") truncated to
  "march 20", so a year change passed; `_DATE_RE` now has a month-year
  alternative (existing fact-ledger tests still pass).
- Unit coverage for new modules (`tests/test_crosscutting.py`): model and
  weight config validation, plan validation, eval schema rejection cases,
  password/JWT/secret-encryption primitives, Stripe signature/price
  mapping, policy categories, observability percentiles/costs/alert
  dedupe, plus chunked-pipeline and HTTP job end-to-end integrations.
- Docs: `docs/ARCHITECTURE.md`, `docs/API_REFERENCE.md` (from the live
  OpenAPI paths), `docs/HONESTY.md` (claims vs non-claims, measured-number
  provenance, audit results). README/CURRENT_STATE/eval README updated for
  the weights source of truth.
- Security audit (2026-12-17): `pip-audit` over both requirements files —
  no known vulnerabilities; `pip check` clean; `npm audit` — 0
  vulnerabilities; repo secret-pattern scan — no matches. Secrets remain
  env-only (`GROQ_API_KEY`, `PHRASIA_JWT_SECRET`, `STRIPE_*`,
  `PHRASIA_AUTH_TOKEN`) or in the git-ignored local settings file.
- Backwards compatibility: legacy strengths still map to levels 2/5/8 (not
  yet deprecated; removal needs a changelog notice first), `GROQ_MODEL`
  pinning unchanged, rerank default values unchanged, local file settings
  unchanged for local/token profiles. Migration notes are in `CHANGELOG.md`.
