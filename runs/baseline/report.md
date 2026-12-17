# Phrasia evaluation report

## Run

- Run at: `2026-12-17T04:23:01.642530+00:00`
- Git SHA: `12a4cb37d8571f2bef45ff6c5d6ab034de4dbc41`
- Config SHA-256: `39970cbf2c0bbf9c90641a3481fb3059f1333ca5cf9f9c0c6d7bf5f854afc05a`
- Dataset SHA-256: `8b720526b3a6614bd47c7c04dc052c9d2e9f5a23b24cb020877a736dad7b6451`
- Dataset: `D:\GitHub\Phrasia\eval\data\prompts.v1.jsonl`
- Provider mode: `local`
- Provider availability: `{"groq_configured": true, "groq_disabled": false, "groq_models": ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]}`
- Seed: `12345`
- Rows: 220 (sources: ai 20, human 200; splits: dev 180, heldout 40)
- Words: 65540

## Headline metrics

| Metric | Value | 95% CI | n |
| --- | ---: | ---: | ---: |
| `hard_violation_rate` | 0.259 | [0.200, 0.318] | 220 |
| `soft_violation_rate` | 0.446 | [0.377, 0.509] | 220 |
| `fact_recall` | 0.983 | [0.977, 0.988] | 209 |
| `fact_precision` | 0.985 | [0.981, 0.989] | 209 |
| `proxy_pass_rate` | 0.527 | [0.459, 0.591] | 220 |
| `unchanged_rate` | 0.064 | [0.032, 0.100] | 220 |
| `changed_share` | 0.033 | [0.024, 0.045] | 220 |
| `sentence_changed_rate` | 0.404 | [0.367, 0.442] | 220 |
| `changed_coverage_rate` | — | — | 0 |
| `fallback_rate` | 0.000 | [0.000, 0.000] | 220 |
| `repair_rate` | 0.000 | [0.000, 0.000] | 220 |
| `error_rate` | 0.000 | [0.000, 0.000] | 220 |
| `grammar_error_delta` | -0.073 | [-0.127, -0.018] | 220 |
| `readability_delta` | 5.684 | [4.624, 6.855] | 220 |
| `perplexity_delta` | -23.614 | [-39.695, -9.302] | 220 |
| `latency_ms_p50` | 302.980 | — | 220 |
| `latency_ms_p95` | 1985.223 | — | 220 |
| `tokens_per_1k_words` | — | — | 0 |
| `cost_usd_per_1k_words` | — | — | 0 |

## Violation codes

| Severity | Code | Rows |
| --- | --- | ---: |
| hard | `changed_quote` | 46 |
| hard | `missing_negation` | 9 |
| hard | `missing_quantifier` | 7 |
| hard | `missing_modal` | 1 |
| hard | `missing_name` | 1 |
| soft | `content_dropped` | 68 |
| soft | `added_claim` | 48 |
| soft | `possible_proposition_change` | 14 |
| soft | `hedge_change` | 8 |
| soft | `possible_entity_order_change` | 5 |
| soft | `changed_number` | 4 |
| soft | `possible_subject_object_change` | 4 |
| soft | `changed_modal` | 1 |
| soft | `possible_event_order_change` | 1 |
| soft | `possible_temporal_order_change` | 1 |

## Style signal (calibrated)

- Model: `phrasia-style-signal/1.0.0 (heuristic-proxy+isotonic:4b7395a7)`
- Decision threshold for FPR/TPR: 0.5
- Mean p(AI): source 0.104, output 0.040

| Metric | Value | 95% CI | n | positives |
| --- | ---: | ---: | ---: | ---: |
| AUROC | 0.983 | [0.9658, 0.9959] | 220 | 20 |
| AUPRC | 0.959 | — | 220 | 20 |
| ECE (10 equal-frequency bins) | 0.015 | [0.0106, 0.04] | 220 | 20 |
| Brier | 0.028 | — | 220 | 20 |

False-positive rate on human text:

| Group | n | Flagged | FPR | 95% CI |
| --- | ---: | ---: | ---: | ---: |
| casual | 1 | 0 | 0.000 | [0.0, 0.7935] |
| non_native | 0 | 0 | — | — |
| informal | 2 | 0 | 0.000 | [0.0, 0.6576] |
| all_human | 192 | 5 | 0.026 | [0.0112, 0.0595] |
| authored_to_spec | 8 | 0 | 0.000 | [0.0, 0.3244] |

AI recall at threshold: 17/20 = 0.850

This is a style signal, not an authorship verdict. FPR groups are small; read the intervals, not just the point estimates.

## By source type

| Group | n | Hard violation | Fact recall | Proxy pass | Grammar Δ | Fallback | p50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| ai | 20 | 0.000 | 1.000 | 0.300 | -0.150 | 0.000 | 108.965 |
| human | 200 | 0.285 | 0.982 | 0.550 | -0.065 | 0.000 | 328.125 |

## By length bucket

| Group | n | Hard violation | Fact recall | Proxy pass | Grammar Δ | Fallback | p50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| long | 36 | 0.611 | 0.979 | 0.111 | -0.250 | 0.000 | 1750.080 |
| medium | 88 | 0.307 | 0.985 | 0.534 | -0.011 | 0.000 | 372.695 |
| short | 96 | 0.083 | 0.982 | 0.677 | -0.062 | 0.000 | 105.935 |

## By split

| Group | n | Hard violation | Fact recall | Proxy pass | Grammar Δ | Fallback | p50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| dev | 180 | 0.267 | 0.984 | 0.511 | -0.050 | 0.000 | 306.540 |
| heldout | 40 | 0.225 | 0.978 | 0.600 | -0.175 | 0.000 | 200.660 |

## By domain

| Group | n | Hard violation | Fact recall | Proxy pass | Grammar Δ | Fallback | p50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| academic | 3 | 0.000 | 1.000 | 0.667 | -0.333 | 0.000 | 140.820 |
| blog | 3 | 0.000 | 1.000 | 0.667 | 0.000 | 0.000 | 337.640 |
| business | 6 | 0.000 | 1.000 | 0.500 | -0.167 | 0.000 | 116.350 |
| casual | 1 | 0.000 | 1.000 | 0.000 | 0.000 | 0.000 | 92.410 |
| economics | 30 | 0.133 | 0.996 | 0.333 | -0.267 | 0.000 | 350.135 |
| education | 1 | 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | 77.770 |
| email | 2 | 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | 179.290 |
| environment | 2 | 0.000 | 1.000 | 0.000 | -0.500 | 0.000 | 119.205 |
| essays | 30 | 0.267 | 0.986 | 0.733 | -0.133 | 0.000 | 340.125 |
| food | 1 | 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | 82.370 |
| general | 3 | 0.000 | 1.000 | 0.667 | 0.000 | 0.000 | 79.070 |
| health | 2 | 0.000 | 1.000 | 0.500 | -0.500 | 0.000 | 105.175 |
| history | 1 | 0.000 | — | 0.000 | 1.000 | 0.000 | 96.730 |
| literature | 60 | 0.650 | 0.963 | 0.600 | 0.017 | 0.000 | 353.960 |
| marketing | 2 | 0.000 | 1.000 | 0.500 | 0.000 | 0.000 | 84.375 |
| non_native | 3 | 0.000 | 1.000 | 0.667 | 0.000 | 0.000 | 237.760 |
| politics | 30 | 0.167 | 0.982 | 0.500 | 0.000 | 0.000 | 287.380 |
| science | 31 | 0.032 | 0.989 | 0.419 | -0.065 | 0.000 | 364.210 |
| storytelling | 2 | 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | 86.660 |
| technical | 3 | 0.000 | 1.000 | 0.333 | 0.000 | 0.000 | 80.680 |
| technology | 2 | 0.000 | 1.000 | 0.000 | 0.000 | 0.000 | 108.965 |
| travel | 2 | 0.000 | 1.000 | 0.000 | 0.000 | 0.000 | 124.610 |

## Caveats

- The internal proxy is a local heuristic pattern signal, not a commercial detector score and not an authorship verdict.
- Embedding similarity and NLI entailment are optional adapters; they are reported as null when disabled.
- Held-out rows are frozen and must not be used for tuning.
- A local-provider run measures the deterministic engine, not the Groq creative path.
- Token and cost metrics are null unless the provider actually reported usage and pricing is configured.
