# N-best + reranking ablation

- Generator: local alternatives engine (`alternatives.generate`, `use_groq=False`, limit 3).
- Provider: local. The Groq paragraph N-best path is implemented and
  unit-tested, but this ablation could not call it (free-plan quota
  unavailable).
- Split: dev only, rows of at most 200 words (the alternatives limit).
- Rows: 8 (skipped for length: 102)
- N=1 is the existing ranker's top pick; N=2/3 rerank its top N.
- Hard fact violations are a filter, so a chosen candidate never has one.

## Candidate count

| Config | Mean p(human) | Mean p(AI) | Hard | Soft | Fact recall | Sentence change | Fallback rows |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| N=1 | 0.611 | 0.389 | 0 | 11 | — | 0.917 | 0 |
| N=2 | 0.611 | 0.389 | 0 | 10 | — | 0.750 | 0 |
| N=3 | 0.673 | 0.327 | 0 | 10 | — | 0.792 | 0 |

## Paired comparisons (p(human), bootstrap 95% CI)

| Comparison | n | Delta | 95% CI | Significant improvement |
| --- | ---: | ---: | ---: | --- |
| N=3 vs N=1 | 8 | 0.063 | [0.000, 0.188] | False |
| N=2 vs N=1 | 8 | 0.000 | [0.000, 0.000] | False |

## Weight sweep at N=3

Only the `human_probability` weight changes; the rest keep their
defaults and the score is renormalized.

| Weights | Mean p(human) | Hard | Soft | Fact recall | Fallback rows |
| --- | ---: | ---: | ---: | ---: | ---: |
| default | 0.673 | 0 | 10 | — | 0 |
| human_0.06 | 0.538 | 0 | 6 | — | 0 |
| human_0.20 | 0.611 | 0 | 8 | — | 0 |
| human_0.50 | 0.673 | 0 | 10 | — | 0 |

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
