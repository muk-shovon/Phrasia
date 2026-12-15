# Notes

## Source projects studied (reference only; not copied, not runtime)

We read the real sources. The local engine implements the studied techniques as **data + rules**. Separately, when a Groq API key is configured, an optional Groq pass performs creative rewriting from a prompt (`backend/engine/data/humanize_guide.md`); Phrasia then validates the candidate locally (fact ledger, anchors, voice, grammar) and falls back to the local engine per paragraph when needed. Without a key there is no runtime provider and no network. The per-project notes below describe the local-engine adaptation; the current direction section at the end is authoritative.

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

- Positioning: "A meaning-safe natural writing editor powered by Groq and checked locally by Phrasia."
- Groq performs creative rewriting when configured (Settings key or `GROQ_API_KEY`; `PHRASIA_GROQ=off` disables it; default model `openai/gpt-oss-120b`, `GROQ_MODEL` pins one model, free-plan fallback models otherwise). Text is sent to Groq only when Groq mode is enabled/configured.
- Phrasia protects facts and validates output locally: fact ledger hard/soft issues, anchors, voice, length, grammar. Failed candidates get a repair attempt, then fall back per paragraph to the local deterministic engine. Free Groq limits may trigger repair or fallback.
- Local mode (no key) keeps processing on the user's machine and is deterministic for the same input + seed. Numbers, names, URLs, quotes, code and protected facts are preserved whenever possible; some sentences intentionally remain unchanged when rewriting risks meaning.
- Proofread (`POST /api/proofread`) is a local report-only comparison with optional user-applied safe corrections.
- The local pattern score is not a commercial AI-detector score, and calibration is a manual log only (diagnostic ratio, never a scale). No system can guarantee that every detector will classify text as human. API keys are not shown in logs or responses.
- Settings: mode/tone/purpose initialize the Humanizer controls; locked keywords are enforced server-side. The legacy `target_score` key remains loadable in old settings files but is not a production stopping threshold and is no longer shown in the UI.
