# Style-signal model card

**Name:** Phrasia style signal
**Version:** `phrasia-style-signal/1.0.0` (heuristic backbone + isotonic
calibration; the exact calibration hash appears in every API response)
**Type:** calibrated AI-like-style probability from local writing-pattern
features
**Status:** this is a style signal, not an authorship detector

## What it does

`predict(text)` returns:

| Field | Meaning |
| --- | --- |
| `p_ai`, `p_human` | Calibrated probability of AI-like style, and its complement |
| `confidence` | `1 - band width`, a summary of calibration uncertainty only |
| `uncertainty_band` | 90% nonparametric bootstrap interval of the isotonic fit, plus a `high`/`medium`/`low` level |
| `per_sentence` | Raw pattern intensity per sentence (explicitly not calibrated) |
| `model_version` | Backbone plus calibration hash |
| `windows` | Per-window raw score and calibrated probability |

Long text is split at sentence boundaries into 300-word windows with a
150-word stride. The document probability is the word-weighted mean of the
calibrated window probabilities. Empty text returns `p_ai: null` rather than a
number.

## Backbone

The shipped backbone is Phrasia's existing deterministic pattern engine
(`backend/engine/proxy.py`): sentence-length variation, vocabulary diversity,
connector density, stock phrasing, triad structure, punctuation habits and
lexicon hits. It is local, deterministic, and explainable through the
pattern highlighter.

**A transformer backbone is not shipped.** The phase specification suggests
DeBERTa-v3 or RoBERTa. This repository's constraint is no heavy
NLP/transformer dependencies, and this environment has no model weights,
training corpus or GPU. Writing a loader that cannot run would be a fake
component, so the `Backbone` protocol is the extension point instead. Adding
one requires: an explicit dependency decision, licensed training data recorded
in `docs/DETECTOR_DATA.md`, a local model artifact, and a new calibration
artifact. Until then the output never claims a transformer.

## Calibration

- Method: isotonic regression (pool-adjacent-violators), fit on **dev only**.
- Fit script: `python -m backend.detector.fit`.
- Points: 311 windows from 180 dev rows (18 AI windows, 293 human windows).
- Probabilities are clamped to 1%-99%. The product never shows an absolute
  authorship claim.
- The band is a bootstrap over calibration points, not a guarantee about an
  individual text.

## Metrics

Proposed ECE target: **≤ 0.05** with 10 equal-frequency bins. ECE is a coarse
summary on small samples; the intervals matter more than the point estimate.

| Evaluation | n | AI | AUROC | AUPRC | ECE | Brier |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 5-fold CV on dev (fitting artifact) | 311 | 18 | 0.959 | 0.683 | 0.017 | 0.022 |
| Full eval run, source text | 220 | 20 | 0.983 [0.966, 0.996] | 0.959 | 0.015 [0.011, 0.040] | 0.028 |
| Held-out split only | 40 | 2 | 0.974 | 1.000 | 0.047 | 0.037 |
| CI smoke subset | 20 | 6 | 0.958 [0.857, 1.000] | 0.976 | 0.114 [0.040, 0.213] | 0.077 |

Reading this honestly: the target is met on cross-validation, the full run and
the held-out point estimate, but **not** on the 20-row smoke subset. The
held-out number rests on 2 AI rows, so its ECE could move a lot with one more
sample. AUPRC is much lower than AUROC on the CV data because only 18 of 311
windows are positive; AUROC alone would look better than the detector is.

## False-positive rate at threshold 0.5 (full run)

| Group | n | Flagged | FPR | 95% CI |
| --- | ---: | ---: | ---: | ---: |
| All natural human text | 192 | 5 | 0.026 | [0.011, 0.060] |
| Informal natural (casual/blog/email/L2/storytelling) | 2 | 0 | 0.000 | [0.000, 0.658] |
| Casual natural | 1 | 0 | 0.000 | [0.000, 0.794] |
| Non-native natural | 0 | 0 | not estimable | — |
| Authored-to-spec (not natural human text) | 8 | 0 | 0.000 | [0.000, 0.324] |

AI recall at the same threshold: 17/20 = 0.85.

The casual and non-native groups are far too small to support a real FPR
claim. The non-native estimate is unavailable because the corpus has no
natural non-native human text; the authored group is shown only as a
directional check and is not evidence about learners.

## Intended use

- A writing aid: showing a probability that a text has AI-like style, with an
  uncertainty band and explanatory pattern highlights.
- Research and regression testing inside this repository.

## Not intended use

- Deciding whether a person cheated, plagiarized, or "used AI". It cannot
  determine authorship.
- Grading, hiring, firing, admissions, journalism verification, immigration,
  or content moderation decisions.
- Any use where a false positive harms a person. Casual, non-native,
  neurodivergent, translated, and heavily edited writing are exactly where
  style detectors tend to be wrong, and this card has only tiny samples of
  two of those groups.
- Reporting the number without the uncertainty band and the caveat.

## Limitations

- Domain shift: calibration came from 19th-century prose plus short AI
  fixtures, not modern chat, email, or technical writing.
- The AI class is small and narrow (20 short fixtures, unrecorded source
  models). It may not represent current LLM output.
- No external detector comparison was possible; no adapter was called.
- The signal is gameable: anything that perturbs surface patterns changes it.
- Sentence-level values are not calibrated probabilities.
- The Humanize page's before/after pattern numbers remain raw pattern counts,
  not calibrated probabilities. Only the Style Signal page shows the
  calibrated value.
- The transformer backbone is absent, as described above.

## Reproduction

```bash
python -m backend.detector.fit
python -m eval.run --config configs/baseline.yaml --out runs/baseline
```

The reliability plot is `docs/assets/style-signal-calibration-v1.svg`.
Data provenance is in `docs/DETECTOR_DATA.md`.
