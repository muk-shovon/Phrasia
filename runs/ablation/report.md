# N-best + reranking ablation

- Generator: local alternatives engine (`alternatives.generate`, `use_groq=False`, limit 3).
- Provider: local. The Groq paragraph N-best path is implemented and
  unit-tested, but this ablation could not call it (free-plan quota
  unavailable).
- Split: dev only, rows of at most 200 words (the alternatives limit).
- Rows: 78 (skipped for length: 102)
- N=1 is the existing ranker's top pick; N=2/3 rerank its top N.
- Hard fact violations are a filter, so a chosen candidate never has one.

## Candidate count

| Config | Mean p(human) | Mean p(AI) | Hard | Soft | Fact recall | Sentence change | Fallback rows |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| N=1 | 0.813 | 0.187 | 0 | 21 | 0.999 | 0.268 | 45 |
| N=2 | 0.866 | 0.134 | 0 | 22 | 0.999 | 0.253 | 45 |
| N=3 | 0.888 | 0.112 | 0 | 22 | 0.999 | 0.264 | 45 |

## Paired comparisons (p(human), bootstrap 95% CI)

| Comparison | n | Delta | 95% CI | Significant improvement |
| --- | ---: | ---: | ---: | --- |
| N=3 vs N=1 | 33 | 0.075 | [0.010, 0.155] | True |
| N=2 vs N=1 | 33 | 0.052 | [0.000, 0.120] | False |

## Weight sweep at N=3

Only the `human_probability` weight changes; the rest keep their
defaults and the score is renormalized.

| Weights | Mean p(human) | Hard | Soft | Fact recall | Fallback rows | Δ vs N=1 | 95% CI |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| default | 0.888 | 0 | 22 | 0.999 | 45 | 0.075 | [0.010, 0.155] |
| human_0.06 | 0.826 | 0 | 15 | 0.999 | 45 | 0.013 | [-0.080, 0.107] |
| human_0.20 | 0.863 | 0 | 19 | 0.999 | 45 | 0.050 | [-0.030, 0.140] |
| human_0.50 | 0.888 | 0 | 22 | 0.999 | 45 | 0.075 | [0.010, 0.155] |

Shipped default: `human_probability` 0.35. It has the only
statistically significant p(human) gain and keeps hard violations at
zero, but one more soft warning than N=1 (22 vs 21).
Conservative alternative if soft warnings count as violations:
**human_0.20** (its p(human) gain is
not statistically significant).

## Reading this honestly

- These are the local engine's alternatives, not Groq's paragraphs.
  They show whether the reranker prefers more human-like candidates
  among real rewrites; they do not prove a Groq quality gain.
- A positive paired CI is required before claiming an improvement.
  If the interval crosses zero, the honest conclusion is 'no
  measurable difference on this sample'.
- Cost: on the Groq path N-best means roughly N provider calls per
  paragraph. The local pool above is generated in one call, so its
  wall time does not scale with N and is not a Groq latency estimate.
- p(human) is a calibrated style probability from a small-corpus
  detector, not an authorship judgment.
