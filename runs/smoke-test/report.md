# Phrasia evaluation report

## Run

- Run at: `2026-12-15T11:43:44.851785+00:00`
- Git SHA: `12a4cb37d8571f2bef45ff6c5d6ab034de4dbc41`
- Config SHA-256: `28fd8c3293277e12b12820078e4a9ad6d42f614326f1da2041b736f37e0db35b`
- Dataset SHA-256: `8b720526b3a6614bd47c7c04dc052c9d2e9f5a23b24cb020877a736dad7b6451`
- Dataset: `D:\GitHub\Phrasia\eval\data\prompts.v1.jsonl`
- Provider mode: `local`
- Provider availability: `{"groq_configured": true, "groq_disabled": false, "groq_models": ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]}`
- Seed: `12345`
- Rows: 20 (sources: ai 6, human 14; splits: dev 20)
- Words: 4896

## Headline metrics

| Metric | Value | 95% CI | n |
| --- | ---: | ---: | ---: |
| `hard_violation_rate` | 0.100 | [0.000, 0.250] | 20 |
| `soft_violation_rate` | 0.600 | [0.350, 0.800] | 20 |
| `fact_recall` | 0.993 | [0.983, 0.999] | 17 |
| `fact_precision` | 0.987 | [0.966, 0.999] | 17 |
| `proxy_pass_rate` | 0.350 | [0.150, 0.550] | 20 |
| `unchanged_rate` | 0.050 | [0.000, 0.150] | 20 |
| `changed_share` | 0.083 | [0.037, 0.146] | 20 |
| `sentence_changed_rate` | 0.507 | [0.389, 0.637] | 20 |
| `changed_coverage_rate` | — | — | 0 |
| `fallback_rate` | 0.000 | [0.000, 0.000] | 20 |
| `repair_rate` | 0.000 | [0.000, 0.000] | 20 |
| `error_rate` | 0.000 | [0.000, 0.000] | 20 |
| `grammar_error_delta` | -0.250 | [-0.450, -0.100] | 20 |
| `readability_delta` | 4.845 | [2.353, 7.923] | 20 |
| `perplexity_delta` | -72.308 | [-153.789, -0.062] | 20 |
| `latency_ms_p50` | 182.610 | — | 20 |
| `latency_ms_p95` | 2443.840 | — | 20 |
| `tokens_per_1k_words` | — | — | 0 |
| `cost_usd_per_1k_words` | — | — | 0 |

## Violation codes

| Severity | Code | Rows |
| --- | --- | ---: |
| hard | `changed_quote` | 2 |
| soft | `content_dropped` | 8 |
| soft | `added_claim` | 5 |
| soft | `possible_proposition_change` | 2 |
| soft | `changed_number` | 1 |
| soft | `possible_entity_order_change` | 1 |
| soft | `possible_subject_object_change` | 1 |

## Style signal (calibrated)

- Model: `phrasia-style-signal/1.0.0 (heuristic-proxy+isotonic:4b7395a7)`
- Decision threshold for FPR/TPR: 0.5
- Mean p(AI): source 0.265, output 0.067

| Metric | Value | 95% CI | n | positives |
| --- | ---: | ---: | ---: | ---: |
| AUROC | 0.958 | [0.8571, 1.0] | 20 | 6 |
| AUPRC | 0.976 | — | 20 | 6 |
| ECE (10 equal-frequency bins) | 0.114 | [0.0403, 0.2128] | 20 | 6 |
| Brier | 0.076 | — | 20 | 6 |

False-positive rate on human text:

| Group | n | Flagged | FPR | 95% CI |
| --- | ---: | ---: | ---: | ---: |
| casual | 0 | 0 | — | — |
| non_native | 0 | 0 | — | — |
| informal | 0 | 0 | — | — |
| all_human | 14 | 1 | 0.071 | [0.0127, 0.3147] |
| authored_to_spec | 0 | 0 | — | — |

AI recall at threshold: 5/6 = 0.833

This is a style signal, not an authorship verdict. FPR groups are small; read the intervals, not just the point estimates.

## By source type

| Group | n | Hard violation | Fact recall | Proxy pass | Grammar Δ | Fallback | p50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| ai | 6 | 0.000 | 1.000 | 0.167 | -0.333 | 0.000 | 105.020 |
| human | 14 | 0.143 | 0.991 | 0.429 | -0.214 | 0.000 | 439.250 |

## By length bucket

| Group | n | Hard violation | Fact recall | Proxy pass | Grammar Δ | Fallback | p50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| long | 3 | 0.333 | 0.994 | 0.000 | -0.667 | 0.000 | 2351.600 |
| medium | 5 | 0.200 | 0.993 | 0.400 | 0.000 | 0.000 | 566.460 |
| short | 12 | 0.000 | 0.993 | 0.417 | -0.250 | 0.000 | 122.680 |

## By split

| Group | n | Hard violation | Fact recall | Proxy pass | Grammar Δ | Fallback | p50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| dev | 20 | 0.100 | 0.993 | 0.350 | -0.250 | 0.000 | 182.610 |

## By domain

| Group | n | Hard violation | Fact recall | Proxy pass | Grammar Δ | Fallback | p50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| academic | 2 | 0.000 | 1.000 | 0.500 | -0.500 | 0.000 | 130.380 |
| business | 1 | 0.000 | 1.000 | 0.000 | 0.000 | 0.000 | 124.050 |
| economics | 1 | 0.000 | 1.000 | 0.000 | 0.000 | 0.000 | 501.000 |
| environment | 1 | 0.000 | — | 0.000 | -1.000 | 0.000 | 88.670 |
| essays | 2 | 0.000 | 1.000 | 1.000 | -0.500 | 0.000 | 428.140 |
| literature | 4 | 0.500 | 0.987 | 0.750 | -0.250 | 0.000 | 454.445 |
| marketing | 1 | 0.000 | — | 0.000 | 0.000 | 0.000 | 73.750 |
| politics | 2 | 0.000 | 1.000 | 0.000 | 0.000 | 0.000 | 1364.550 |
| science | 3 | 0.000 | 0.978 | 0.000 | -0.333 | 0.000 | 858.540 |
| storytelling | 1 | 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | 79.830 |
| technical | 1 | 0.000 | 1.000 | 0.000 | 0.000 | 0.000 | 88.950 |
| technology | 1 | 0.000 | 1.000 | 0.000 | 0.000 | 0.000 | 121.370 |

## Caveats

- The internal proxy is a local heuristic pattern signal, not a commercial detector score and not an authorship verdict.
- Embedding similarity and NLI entailment are optional adapters; they are reported as null when disabled.
- Held-out rows are frozen and must not be used for tuning.
- A local-provider run measures the deterministic engine, not the Groq creative path.
- Token and cost metrics are null unless the provider actually reported usage and pricing is configured.
