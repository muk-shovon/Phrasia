# Phrasia

Phrasia is a local, deterministic writing workspace for humanizing English text, checking it against your own references, spotting common AI-style patterns, and keeping local history.

## Current direction: no network, no model

- **Local by default, Groq optional.** The deterministic rule engine needs no network. If you add a Groq API key (Settings, or `GROQ_API_KEY`), Humanize also sends each paragraph to Groq for an AI rewrite that follows `backend/engine/data/humanize_guide.md`, with the rule engine as fallback. No neural/transformer/ML-framework model, no heavy dependency, no local model download.
- **Online/offline identical.** Online deployment means hosting Phrasia itself on your server. Offline means `python run.py` on your machine. Both run the same local rule+table engine. No provider keys.
- **No voice feature.** Voice/style-profile code is removed; grammatical voice is never changed.
- **Deterministic.** Same input + same seed = same output.
- **Honest.** Results are a writing aid. Third-party detectors are probabilistic and may still flag output. No claim of "guaranteed", "undetectable", or "100% human". School/publisher AI-disclosure rules still apply. The local proxy is not any detector's score.

## Run

```bash
python run.py
```

Offline-capable. No key. No network call. Python-only end users can use the committed `frontend/dist/`; contributors use Node 20 for typecheck/build.

```bash
pytest
cd frontend
npm.cmd run typecheck   # Windows; npm run typecheck on macOS/Linux
npm.cmd run build
```

On Windows use `npm.cmd`, not `npm.ps1`.

## Settings

`data/settings.json`, provider-free. Keep the visual style. Sensible defaults; you should not need to touch it.

- **Mode:** Basic / Aggressive / Enhanced / Ninja.
- **Tone:** casual / professional / academic / marketing / storytelling.
- **Variation:** "Same result every time" (fixed seed + seed number) or "New result each time." Helper: "Controls how different each run is."
- **Target AI-signal score:** stop when local score <= target. Helper: "Lower means more rewriting."
- **Max rounds:** 1-4; default depends on Mode.
- **Skip extra rounds if text is already clean:** replaces early-stop density.
- **Keep some sentences nearly unchanged:** percentage, default ~20%.
- **Locked keywords:** words/phrases that must never change. Numbers, names, citations, code, quotes, URLs, technical terms are also protected.

Buttons: **Save settings**, **Clear history**, **Clear cache**.

Removed: `Use hosted rewriting`, `Fall back to local engine`, `Temperature`, `Timeout`, provider/API key/model/`Test key`, `Early-stop density`. Safe migration drops `llm_cache` and ignores old provider settings.

## Engine

Deterministic local engine in `backend/engine/`: `clean`, `blocks`, `sentences`, `protect`, `plan`, `rules`, `ranker`, `validators`, `skill.scan`, `apply_skill`, `assemble`. `backend/engine/data/ai_patterns.json` is the 26-section pattern catalog; `docs/reference/humanizer-SKILL.md`. No active↔passive. Passive is flagged only.

## Data

SQLite `data/phrasia.db`. No `llm_cache`. Voice `style_profiles` removed. Other data stays local. No runtime network. Nothing leaves your machine. Online deployment sends data only to your own server.

## Docs

`SUMMARY.md`, `docs/NOTES.md`, `docs/THIRD_PARTY.md`, `docs/DATA_SOURCES.md` (build-time asset sources; filled in later steps), `CHANGELOG.md`, `DECISIONS.md`.
