# Phrasia evaluation report

## Run

- Run at: `2026-12-16T06:26:53.875006+00:00`
- Git SHA: `12a4cb37d8571f2bef45ff6c5d6ab034de4dbc41`
- Config SHA-256: `b126cf22eb54b3d837b69f9a316d8ce111b7765b8cfe763e7b9749de477dd861`
- Dataset SHA-256: `8b720526b3a6614bd47c7c04dc052c9d2e9f5a23b24cb020877a736dad7b6451`
- Dataset: `D:\GitHub\Phrasia\eval\data\prompts.v1.jsonl`
- Provider mode: `local`
- Provider availability: `{"groq_configured": true, "groq_disabled": false, "groq_models": ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]}`
- Seed: `12345`
- Rows: 40 (sources: ai 2, human 38; splits: heldout 40)
- Words: 12313

## Headline metrics

| Metric | Value | 95% CI | n |
| --- | ---: | ---: | ---: |
| `hard_violation_rate` | 0.225 | [0.100, 0.375] | 40 |
| `soft_violation_rate` | 0.400 | [0.250, 0.550] | 40 |
| `fact_recall` | 0.978 | [0.962, 0.990] | 39 |
| `fact_precision` | 0.979 | [0.963, 0.993] | 39 |
| `proxy_pass_rate` | 0.600 | [0.450, 0.750] | 40 |
| `unchanged_rate` | 0.100 | [0.025, 0.200] | 40 |
| `changed_share` | 0.023 | [0.011, 0.041] | 40 |
| `sentence_changed_rate` | 0.323 | [0.247, 0.402] | 40 |
| `changed_coverage_rate` | — | — | 0 |
| `fallback_rate` | 0.000 | [0.000, 0.000] | 40 |
| `repair_rate` | 0.000 | [0.000, 0.000] | 40 |
| `error_rate` | 0.000 | [0.000, 0.000] | 40 |
| `grammar_error_delta` | -0.175 | [-0.350, -0.025] | 40 |
| `readability_delta` | 4.150 | [1.918, 7.271] | 40 |
| `perplexity_delta` | -9.065 | [-24.678, 3.367] | 40 |
| `latency_ms_p50` | 188.270 | — | 40 |
| `latency_ms_p95` | 1499.199 | — | 40 |
| `tokens_per_1k_words` | — | — | 0 |
| `cost_usd_per_1k_words` | — | — | 0 |

## Violation codes

| Severity | Code | Rows |
| --- | --- | ---: |
| hard | `changed_quote` | 8 |
| hard | `missing_negation` | 1 |
| hard | `missing_quantifier` | 1 |
| soft | `content_dropped` | 13 |
| soft | `added_claim` | 8 |
| soft | `hedge_change` | 3 |
| soft | `changed_modal` | 1 |
| soft | `changed_number` | 1 |
| soft | `possible_entity_order_change` | 1 |
| soft | `possible_proposition_change` | 1 |
| soft | `possible_subject_object_change` | 1 |

## Style signal (calibrated)

- Model: `phrasia-style-signal/1.0.0 (heuristic-proxy+isotonic:4b7395a7)`
- Decision threshold for FPR/TPR: 0.5
- Mean p(AI): source 0.097, output 0.051

| Metric | Value | 95% CI | n | positives |
| --- | ---: | ---: | ---: | ---: |
| AUROC | 0.974 | [0.9342, 1.0] | 40 | 2 |
| AUPRC | 1.000 | — | 40 | 2 |
| ECE (10 equal-frequency bins) | 0.047 | [0.0116, 0.1158] | 40 | 2 |
| Brier | 0.037 | — | 40 | 2 |

False-positive rate on human text:

| Group | n | Flagged | FPR | 95% CI |
| --- | ---: | ---: | ---: | ---: |
| casual | 0 | 0 | — | — |
| non_native | 0 | 0 | — | — |
| informal | 1 | 0 | 0.000 | [0.0, 0.7935] |
| all_human | 37 | 2 | 0.054 | [0.015, 0.177] |
| authored_to_spec | 1 | 0 | 0.000 | [0.0, 0.7935] |

AI recall at threshold: 2/2 = 1.000

This is a style signal, not an authorship verdict. FPR groups are small; read the intervals, not just the point estimates.

## By source type

| Group | n | Hard violation | Fact recall | Proxy pass | Grammar Δ | Fallback | p50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| ai | 2 | 0.000 | 1.000 | 0.000 | 0.000 | 0.000 | 81.690 |
| human | 38 | 0.237 | 0.977 | 0.632 | -0.184 | 0.000 | 248.690 |

## By length bucket

| Group | n | Hard violation | Fact recall | Proxy pass | Grammar Δ | Fallback | p50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| long | 8 | 0.250 | 0.985 | 0.125 | -0.750 | 0.000 | 1350.870 |
| medium | 12 | 0.333 | 0.978 | 0.667 | 0.083 | 0.000 | 308.115 |
| short | 20 | 0.150 | 0.974 | 0.750 | -0.100 | 0.000 | 72.550 |

## By split

| Group | n | Hard violation | Fact recall | Proxy pass | Grammar Δ | Fallback | p50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| heldout | 40 | 0.225 | 0.978 | 0.600 | -0.175 | 0.000 | 188.270 |

## By domain

| Group | n | Hard violation | Fact recall | Proxy pass | Grammar Δ | Fallback | p50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| business | 1 | 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | 64.520 |
| economics | 8 | 0.125 | 0.996 | 0.500 | -0.500 | 0.000 | 102.545 |
| email | 1 | 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | 69.760 |
| essays | 6 | 0.167 | 0.989 | 0.667 | -0.167 | 0.000 | 366.130 |
| general | 2 | 0.000 | 1.000 | 0.500 | 0.000 | 0.000 | 71.920 |
| literature | 10 | 0.700 | 0.932 | 0.800 | 0.000 | 0.000 | 172.765 |
| marketing | 1 | 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | 75.160 |
| politics | 3 | 0.000 | 0.995 | 0.333 | 0.000 | 0.000 | 1148.150 |
| science | 5 | 0.000 | 0.985 | 0.200 | -0.400 | 0.000 | 316.350 |
| storytelling | 1 | 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | 61.830 |
| technical | 1 | 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | 74.330 |
| travel | 1 | 0.000 | 1.000 | 0.000 | 0.000 | 0.000 | 70.770 |

## Caveats

- The internal proxy is a local heuristic pattern signal, not a commercial detector score and not an authorship verdict.
- Embedding similarity and NLI entailment are optional adapters; they are reported as null when disabled.
- Held-out rows are frozen and must not be used for tuning.
- A local-provider run measures the deterministic engine, not the Groq creative path.
- Token and cost metrics are null unless the provider actually reported usage and pricing is configured.
