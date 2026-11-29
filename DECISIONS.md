# Decisions

- Fully offline-capable deterministic rule+table engine. No external API, no API key, no outbound network call at runtime. No neural/transformer/ML framework, no spaCy models, torch, transformers, ollama, NLTK corpora downloads. No heavy dependency. Runtime is pure lookups and light arithmetic.
- Online deployment means hosting Phrasia itself; online/offline run the identical local engine. Removed LLM providers, provider settings, hosted-rewriting toggle, offline-fallback toggle, temperature, timeout, API key, model and Test key fields. The words "online-first" are not used.
- Safe migration drops `llm_cache`; provider settings are ignored; other user data is kept. Previously voice `style_profiles` is removed with backup-then-drop.
- Deterministic and seedable. `variation` / seed; `variation_mode` fixed=same result every time vs new=new result each time.
- Settings page is simple/provider-free. Defaults are sensible. Keep visual style.
- Grammatical voice is never converted. No active↔passive rewriting. Passive voice is flagged for review only. `passive-active` and `skill-passive-needed` removed.
- `ai_patterns.json` is the single catalog; currently 26 sections. `docs/reference/humanizer-SKILL.md` retained. `Voice`/`Passive voice` headings are writing-craft references, not a voice feature.
- SQLite in `data/phrasia.db` stores documents, versions, references, analyses, learning tables, and feedback. `require_owner()` is a no-op; server binds to 127.0.0.1.
- No voice feature. No `style_profiles`. No `/api/style-profiles`.
- Results are a writing aid. Third-party detectors are probabilistic. No guarantee. No "undetectable". No "100% human". Local proxy is not any detector's score.
- `npm run typecheck`, `npm run build`, `pytest`. No runtime network test.
