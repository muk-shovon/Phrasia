# Phase 0 report: discovery and committed baseline

> "Natural, meaning-safe rewriting with an honest style signal."

Status: complete. Baseline commit `7268331` on `logics`. No rewriting-pipeline
code was changed to produce this report.

## 1.5 Discovery

Audited the repository as it stood before any new phase work. Everything below
was checked against the working tree, not taken from earlier notes.

| Check | Result |
| --- | --- |
| Test suite | `pytest -q` -> **664 passed**, 1 deprecation warning (httpx/starlette), 104 s |
| Dataset validity | `python -m eval.dataset eval/data/prompts.v1.jsonl --minimum 200` -> 220 rows, 200 human / 20 AI, 180 dev / 40 heldout, 65,540 words |
| Fake/simulated components | None. Grep for fake/mock/stub/simulate/placeholder in `backend/` returns only text-protection placeholders and quality terms ("fake change" = cosmetic edit), never a simulated provider or detector |
| Secrets in tree | Clean (no `gsk_*`, `sk_live/test_*`, `whsec_*`, private keys, AWS keys in backend, configs, or frontend source) |
| Committed run artifacts | `.gitignore` tracks only `runs/baseline/summary.json`; every other run is local |
| Provider wiring | `eval/provider.py` calls the real engine; `local` mode is deterministic and needs no key. `groq_configured: true` was reported because a key exists in the environment/settings, but the baseline made **zero** Groq calls |
| Baseline reproducibility | Re-running `configs/baseline.yaml` produced metrics identical to the 2026-12-15 baseline (all paired deltas 0.000) |

Known gaps carried into the baseline, unchanged by this phase:

- Groq output, Groq N-best and Groq latency are **unmeasured** (free-plan daily
  quota exhausted). Configs exist; no numbers are claimed.
- The 20 AI rows in the corpus have `source_model: unknown`; no multi-LLM AI
  corpus and no natural non-native human corpus.
- No GPU / training stack, so the Phase 4 gate cannot be executed even if it
  passed (it did not; see `docs/FINETUNE_DECISION.md`).
- Durable queue, rate limits and jobs are SQLite single-process (no
  Redis/Postgres available).

## Phase 0: committed baseline run

Command:

```
python -m eval.run --config configs/baseline.yaml --out runs/baseline --force
```

Provenance (`runs/baseline/report.md`):

- Git SHA `12a4cb37d8571f2bef45ff6c5d6ab034de4dbc41` (pre-commit tree; the
  commit itself is `7268331`)
- Config SHA-256 `39970cbf...afc05a`
- Dataset SHA-256 `8b720526...7b6451`
- Provider `local`, seed `12345`, 220 rows, 65,540 words, 0 errors

### Baseline numbers (local engine, level 5 default)

| Metric | Value | 95% CI | n |
| --- | ---: | ---: | ---: |
| Hard-violation rate | 0.259 | [0.200, 0.318] | 220 |
| Soft-violation rate | 0.446 | [0.377, 0.509] | 220 |
| Fact recall | 0.983 | [0.977, 0.988] | 209 |
| Fact precision | 0.985 | [0.981, 0.989] | 209 |
| Local proxy pass rate | 0.527 | [0.459, 0.591] | 220 |
| Unchanged rate | 0.064 | [0.032, 0.100] | 220 |
| Changed word share | 0.033 | [0.024, 0.045] | 220 |
| Changed sentence share | 0.404 | [0.367, 0.442] | 220 |
| Fallback / repair / error rate | 0.000 | - | 220 |
| Grammar error delta | -0.073 | [-0.127, -0.018] | 220 |
| Readability delta | +5.684 | [4.624, 6.855] | 220 |
| Perplexity delta | -23.614 | [-39.695, -9.302] | 220 |
| Latency p50 / p95 | 303 ms / 1,985 ms | - | 220 |
| Tokens / cost per 1k words | null | - | 0 |

Style signal on the same corpus: source mean p(AI) 0.104, output 0.040;
AUROC 0.983 [0.966, 0.996], ECE 0.015.

Hard-violation codes are dominated by `changed_quote` (46 rows), then
`missing_negation` (9), `missing_quantifier` (7), `missing_modal` (1),
`missing_name` (1). This is the documented baseline reality of the
deterministic engine on quoted human prose, not a new regression; the gate
caps it at 0.30 absolute and forbids any increase.

### Comparison with the previous baseline

`python -m eval.compare runs/baseline-prev runs/baseline` (paired bootstrap,
220 prompts):

| Metric | Before | After | Delta | 95% CI |
| --- | ---: | ---: | ---: | --- |
| Hard-violation rate | 0.259 | 0.259 | 0.000 | [0.000, 0.000] |
| Soft-violation rate | 0.446 | 0.446 | 0.000 | [0.000, 0.000] |
| Fact recall | 0.983 | 0.983 | 0.000 | [0.000, 0.000] |
| Fact precision | 0.985 | 0.985 | 0.000 | [0.000, 0.000] |
| Proxy pass rate | 0.527 | 0.527 | 0.000 | [0.000, 0.000] |
| Unchanged rate | 0.064 | 0.064 | 0.000 | [0.000, 0.000] |
| Changed word share | 0.033 | 0.033 | 0.000 | [0.000, 0.000] |
| Grammar error delta | -0.073 | -0.073 | 0.000 | [0.000, 0.000] |
| Latency p50 (ms) | 363.4 | 303.0 | -60.4 | - |
| Latency p95 (ms) | 2,181.1 | 1,985.2 | -195.9 | - |

Latency moved only because the machine was less loaded; it is not a code
change and no speed claim is made from it.

## What changed

- No pipeline, config, prompt or model change.
- One labelled baseline commit (`7268331`) containing the accumulated
  Phases 0-5 work, cross-cutting hardening, positioning, and
  `runs/baseline/summary.json`.
- This report, the working-protocol baseline note, and stale "uncommitted"
  section headers updated in the follow-up docs commit.

## Regressions

None. Every paired metric delta is exactly zero; hard-violation rate did not
rise.

## Open questions / next

1. Groq baseline, Groq N-best and Groq latency remain blocked on quota; they
   are the only path to style-signal claims above the local engine.
2. The next phase must be proposed with its own short plan (files, risks,
   metrics) and wait for approval, per `docs/WORKING_PROTOCOL.md`.
3. Baseline numbers above are the reference for every future
   `eval.compare`; regenerate only with a documented reason.
