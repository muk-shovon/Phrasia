# Detector data

What the style signal was fitted and evaluated on, where it came from, and
what it may be used for. The detector is a local style heuristic plus
isotonic calibration; no third-party AI-detection dataset was used.

## Version

- Dataset: `eval/data/prompts.v1.jsonl` (version 1.0.0)
- Manifest: `eval/data/prompts.v1.manifest.json` (sha-256 of the JSONL inside)
- Calibration artifact: `backend/detector/data/calibration.v1.json`
- Builder: `python -m eval.build_dataset` (see `eval/README.md`)

## Sources

| Source | Rows | License / terms | Used for |
| --- | ---: | --- | --- |
| Project Gutenberg ebooks: The Adventures of Sherlock Holmes (#1661), Pride and Prejudice (#1342), On the Origin of Species (#2009), The Wealth of Nations (#3300), The Federalist Papers (#1404), The Souls of Black Folk (#408) | 180 windows | Public domain in the United States. Project Gutenberg's terms apply to redistribution of the raw files; the extracted paragraphs are public-domain text. | Human controls, all length buckets |
| Repository fixtures (`tests/fixtures/*.txt`, `ai_fixtures.json`, `ai_sample_*.txt`) | 12 human + 20 AI | Project-owned test fixtures | Human controls and all AI inputs |
| Authored-to-spec rows (`hum-curated-*`: email, blog, non-native) | 8 | Project-owned, written to the eval spec | Coverage only; tagged `provenance: authored_to_spec` and excluded from natural-human FPR |

No commercial detector output, no detector-benchmark dataset, and no scraped
service data is included. External detector adapters exist in
`eval/detectors/external.py` but are disabled by default and were not called.

## What is used for fitting

- Only `split: dev` rows. The builder records 180 dev / 40 held-out rows.
- Held-out rows are frozen and are never read by
  `python -m backend.detector.fit`. They are used once for final evaluation.
- Calibration points are windows, not documents: 311 windows, of which 18 are
  AI-labeled.

## Known limits of this data

- The human corpus is mostly 19th-century literary and political prose. It is
  not a modern inbox, chat log or support queue.
- The AI inputs are 20 short repository fixtures whose original source models
  are not recorded. This is not a multi-LLM corpus.
- Email, blog and non-native rows are authored to spec, not collected from
  real writers or learners. They are never counted as natural human FPR.
- Non-native human text is absent from the natural corpus, so non-native FPR
  is not estimable; the authored group is reported separately with n=3.

## Privacy

The dataset contains only public-domain text and repository fixtures. No user
text, saved document, or Groq request is included.

## Adding data

Any new source must be recorded here with its license, and the dataset hash in
the manifest and calibration artifact must be regenerated. Do not tune on the
held-out split. If a future transformer backbone needs training data, that
data must be licensed for the purpose and listed in this file before it is
used.
