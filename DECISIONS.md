# Decisions

Current decisions. An earlier step that removed hosted providers entirely
(see `CHANGELOG.md` history) is superseded by the optional-Groq design below.

- **Positioning:** "A meaning-safe natural writing editor powered by Groq and checked locally by Phrasia."
- **Groq is the primary creative rewriter when configured.** Key from
  `GROQ_API_KEY` (wins) or the local Settings file; `PHRASIA_GROQ=off`
  disables it. Default model `openai/gpt-oss-120b`; `GROQ_MODEL` pins a
  single model, otherwise `qwen/qwen3.8-27b` then `openai/gpt-oss-20b` are
  fallbacks. Text leaves the machine only for Groq calls the user initiates
  in Groq mode. The key is write-only: never logged, never returned by the
  API (only `groq_key_set`), displayed masked in the UI.
- **Local checks are the acceptance gate.** The fact ledger's hard issues
  (numbers/dates/times, names, URLs, quotes/citations/code, negations,
  quantifiers, strong modals, exact actions, high-confidence date-action
  re-pairing, active proper-name role swaps) reject candidates; soft issues
  (order, roles, hedges, added/dropped content) are warnings. Anchor, voice,
  length, and grammar checks also apply. This includes purpose, tone/
  register, strength, and locked keywords in the Groq prompt.
- **The local deterministic engine is the fallback**, per paragraph and for
  whole documents, and the only path without a key. It is seed-deterministic
  (`variation`/seed); Groq results are not reproducible.
- **Repair before fallback.** A rejected candidate gets one repair call with
  typed `failure_hints`; free-plan 429s are paced per model and retried on
  the alternate model before the local engine takes over.
- **Grammatical voice is never converted.** The local engine never converts
  active↔passive; Groq candidates must preserve voice to be accepted.
  Passive constructions are flagged for review only.
- **Proofread is report-only.** `POST /api/proofread` never edits text;
  safe mechanical corrections are returned as suggestions for the user to
  apply or revert, and never touch quotes/code/URLs.
- **No detector claims.** The local pattern signal is a heuristic
  writing-pattern score, not a commercial AI-detector score. No system can
  guarantee that every detector will classify text as human. Calibration
  rows are a manual log: the diagnostic mean ratio is reported for
  information only and is never used to scale or train the local signal.
- **Settings:** mode/tone/purpose from Settings initialize the Humanizer
  controls; locked keywords are read server-side when a request omits them.
  The legacy `target_score` key remains loadable and API-accepted for old
  settings files, but it is not shown in the UI and is not a production
  stopping threshold (the planner parameter that once used it is not on the
  production path).
- **Data stays local** in SQLite `data/phrasia.db` (documents, versions,
  references, feedback, calibration log). Safe migration drops the obsolete
  `llm_cache` table and ignores unknown settings keys without errors.
- **Verification:** `pytest -q`, `npm run typecheck`, `npm run build`.
  Tests fake/disable Groq and make no real network calls.
