# Naturalness prompt experiment (reverted)

Status: negative result, reverted before commit. No prompt or guide change
from this experiment is in the tree.

## Hypothesis

Adding guidance for repeated sentence subjects/openings, flat rhythm and more
stock AI words to `backend/engine/data/humanize_guide.md` and
`backend/core/ai.py` (`COMPACT_RULES`, `SECOND_PASS`) would reduce the local
style signal on real Groq rewrites without weakening the fact ledger or
validators.

## What was measured

Both runs used the real Groq provider on the 8-prompt smoke subset
(`configs/groq.yaml` subset `smoke`, provider mode `groq`, `n=8` prompts,
6 successful in both runs).

- Before: `runs/groq-smoke-pre` (local artifact, git-ignored)
- After: `runs/groq-smoke-post` (local artifact, git-ignored)
- Paired comparison: `runs/groq-smoke-compare.md`

Provider errors: 2 before (one free-plan rate-limit error, one "could not
produce a valid changed result"), 1 after (same invalid-result error). The
Groq free-plan quota makes repetitions noisy and slow.

## Result

Paired `eval.compare` (n=8 prompts, provider mode `groq`):

| Metric | Before | After | Delta | 95% CI |
| --- | ---: | ---: | ---: | ---: |
| Hard-violation rate | 0.000 | 0.000 | 0.000 | [0.000, 0.000] |
| Soft-violation rate | 1.000 | 0.833 | -0.167 | [-0.500, 0.000] |
| Fact recall | 0.835 | 0.568 | -0.267 | [-0.800, 0.000] |
| Fact precision | 0.847 | 0.847 | 0.000 | [0.000, 0.000] |
| Local proxy pass rate | 0.167 | 0.333 | 0.167 | [0.000, 0.500] |
| Error rate | 0.250 | 0.125 | -0.125 | [-0.375, 0.000] |

On the 6 prompts that succeeded in both runs:

- Hard violations stayed 0 in both.
- Soft violations: 15 before, 14 after.
- Fact recall: the drop is one prompt (`ai-sample-01`, 1.0 -> 0.2) where the
  rewrite dropped both `can` modals when joining clauses. The other two
  prompts with facts were unchanged (0.5714 and 0.9333).
- Output style-signal mean p(AI): 0.351 before -> 0.559 after. Three AI
  fixtures became more AI-like by the style signal
  (`ai-fixture-academic_abstract` 78.2 -> 83.0, `ai-fixture-nature`
  64.1 -> 76.0, `ai-fixture-product_copy` 67.5 -> 74.2 internal proxy score;
  p(AI) 0.167/0.25/0.167 -> 0.833/0.833/0.833).
- Local proxy pass count: 1/6 -> 2/6 (one prompt crossed the 40 threshold).

## Local smoke gate (unchanged engine)

`python -m eval.run --config configs/smoke.yaml --out runs/smoke --force`
then `python -m eval.gate --config configs/smoke.yaml --current runs/smoke
--baseline eval/data/smoke_baseline.json`:

- 20 rows, 0 errors, gate passed.
- Hard violation 0.1000, soft 0.6000, fact recall 0.9930, all deltas 0.

The local deterministic engine does not read the AI prompt files, so this is
the expected unchanged result.

## Decision

Reverted. The change did not improve the measured naturalness signal (three
AI fixtures moved the wrong way), and it lost modal meaning on one AI prompt
without a validator catching it. Meaning-safety and the style signal both
argue against keeping it. Re-testing with a larger real-provider sample is
blocked by Groq free-plan quota; no simulated provider numbers are used.

The UI mojibake fix (`frontend/src/pages/humanize.ts` and rebuilt
`frontend/dist`) landed separately in commit `6a87901`.
