# Third-party notices

## rudra496/StealthHumanizer

- Project: [rudra496/StealthHumanizer](https://github.com/rudra496/StealthHumanizer)
- Version referenced: `main` at study time (2026)
- License: MIT
- Used for: studied multi-pass humanization pipeline, prompt engineering, protected-region masking, post-processing, style presets, intensity rounds, semantic-fidelity checks, and re-humanize-flagged-sentences logic. Summarized in [`docs/NOTES.md`](NOTES.md). No code is copied; the Python implementation in Phrasia is original. The upstream `VoicePrint` feature is not used and Phrasia has no voice feature.

## blader/humanizer

- Project: [blader/humanizer](https://github.com/blader/humanizer)
- Version referenced: 5.0.0 (README/SKILL.md studied again for the deep-humanization pass)
- License: MIT
- Local reference: [`docs/reference/humanizer-SKILL.md`](reference/humanizer-SKILL.md)

Phrasia adapts the upstream pattern taxonomy and uses credited example inputs in its fixtures. The Python implementation, rule data, hints, and interface wording in Phrasia are original. The upstream copyright and MIT license remain with its authors and contributors; the reference file retains its `license: MIT` header. Design ideas taken (in Phrasia's own wording): leave already-natural writing alone, read the result aloud as the writer, protect quotations/conclusions, and treat weak signals as weak alone.

## jooray/humanizer

- Project: [jooray/humanizer](https://github.com/jooray/humanizer)
- License: MIT (per its README)
- Used for: studied its pattern list and workflow ideas only — no-fabrication rule, synonym cycling ("one name for one thing"), structural uniformity / connective pile-up / treadmill effects, and a final audit pass. Summarized as design ideas in [`docs/NOTES.md`](NOTES.md); no code or catalog text is copied.

## rbaddam/humanizer

- Project: [rbaddam/humanizer](https://github.com/rbaddam/humanizer)
- License: as stated in its SKILL.md attribution (skill framework derived from humanizer v2.5.1 under MIT; pattern catalog based on Wikipedia's "Signs of AI writing", CC BY-SA)
- Used for: studied its context-first rules only — detect the context before rewriting, "cut, don't upgrade", never touch technical terms, avoid perfect parallel structure by rule. Ideas paraphrased in Phrasia's own words; no code or catalog text is copied.

## gencharitaci/humanize-skills

- Project: [gencharitaci/humanize-skills](https://github.com/gencharitaci/humanize-skills)
- Version referenced: `main` at study time (2026)
- License: CC BY 4.0 (attribution required)
- Used for: studied surface + structural pass, no-edit gate, fact-lock, document mode, light/strict/minimal modes, `core-rules.md`, `structural-pass.md`, `languages/en.md`, `modes/*`. No code is copied; ideas only. Attribution to gencharitaci.

## Wikipedia

Wikipedia's [“Signs of AI writing”](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing) informed the organization of the local style-pattern catalog. Wikipedia content is attributed to its contributors under Wikipedia's applicable terms; Phrasia does not copy that page into the runtime catalog.
