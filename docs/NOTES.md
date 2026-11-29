# Notes

## Source projects studied (reference only; not copied, not runtime)

We read the real sources. Phrasia implements everything as **data + rules**, not prompts. No runtime provider. No network.

### rudra496/StealthHumanizer (MIT)

- Protected regions first: code/links/URLs/mentions/blockquotes restored verbatim; Phrasia protects URLs, emails, code, citations, quotes, numbers, units, names, locked keywords.
- Style-aware prompt assembly / style presets: Phrasia keeps a local `mode` + `tone`, no prompt to a model. Tone presets casual/professional/academic/marketing/storytelling retained.
- Chunking at sentence boundaries: Phrasia is stricter, per-sentence.
- Pass 1 + deterministic post-processing + local scoring + multi-pass re-humanize flagged sentences + semantic fidelity. Phrasia plans per-sentence operations, rescans, re-runs only flagged sentences, never converts voice, has no LLM pass.
- Its `VoicePrint` is not used. No voice feature.

### blader/humanizer (MIT)

- 26 patterns in groups A-F; `docs/reference/humanizer-SKILL.md`. Humanizer skill: "Rewrite AI-sounding text so it reads like the writer without changing what it says."
- Tier A automatic / tier B validator-ranker / tier C review. Strong vs weak-alone. Weak signals need companions; five strongest can act on one sighting. Informal register unchanged unless two tells. No-edit gate. Keep `ai_patterns.json`.
- Passive voice / missing subject is weak-alone and flagged, not converted. No active<->passive.
- Current blader layout + Hermes port patterns 27-34 are references; target sections 27-28 in a later step.

### gencharitaci/humanize-skills (CC BY 4.0, attribution required)

- Surface + structural pass; no-edit gate; fact-lock; document mode; light/strict/minimal; `core-rules.md`, `structural-pass.md`, `languages/en.md`, `modes/*`. Phrasia reuses ideas, attributes in `docs/THIRD_PARTY.md`, adds no dependency.

### Commercial humanizers/detectors (public descriptions; internals unknown)

- Ideas only: basic/aggressive/enhanced/ninja, keyword lock, shorten/simplify, alternatives, heatmap, target score, checked-in-real-detector calibration. Not scraped, not trained on, no external calls. No "undetectable".

## Phrasia current direction

- Fully offline-capable rule+table engine; online/offline identical; no external API, key, model, network.
- Step 1 completed in this workflow: provider/hosted settings removed, provider-free Settings page, `llm_cache` dropped, no-network test. Not yet implemented: shipped build-time assets (frequency/substitution/weights), proxy detector heatmap, sections 27-28, operation modules, audit loop, UI extras. Those are later explicit steps. Nothing is faked.
