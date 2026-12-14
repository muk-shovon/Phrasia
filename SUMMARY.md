# Phrasia summary

**A meaning-safe natural writing editor powered by Groq and checked locally by Phrasia.**

Groq performs creative rewriting when configured. Phrasia protects facts and validates output locally. The local deterministic engine is the fallback.

## Modes

- **Groq configured** (`GROQ_API_KEY` env var, which wins, or a key saved in
  Settings; `PHRASIA_GROQ=off` disables it): Humanize sends the text to Groq
  with the selected purpose, tone/register, strength, and locked keywords,
  then checks candidates locally before acceptance. Default model
  `openai/gpt-oss-120b` (`GROQ_MODEL` pins one model; otherwise free-plan
  fallback models are tried in order). Text is sent to Groq only when Groq
  mode is enabled/configured.
- **Local mode** (no key): fully offline deterministic rule+table engine in
  `backend/engine/`; processing stays on the user's machine; same input +
  same seed = same output. Grammatical voice is never converted.

## Safety pipeline

Candidates must pass the fact ledger (hard: numbers/dates, names, URLs,
quotes/citations/code, negations, quantifiers, strong modals, exact actions,
high-confidence date-action re-pairing and active role swaps), anchor/voice/
length checks, and grammar sanity. Soft findings (order, roles, added or
dropped content) are warnings. Failed candidates get one repair attempt with
typed hints, then fall back per paragraph to the local engine. Free Groq
limits may trigger repair or fallback instead of failing the document.

Numbers, names, URLs, quotes, code and protected facts are preserved
whenever possible. Some sentences intentionally remain unchanged when
rewriting risks meaning.

## Proofread

`POST /api/proofread` compares original vs. rewrite locally: meaning status,
exact changed values, grammar/layout warnings, style tells, risky sentences,
and an optional safe-correction suggestion. It never edits text by itself.

## Settings and data

Settings live in local `data/settings.json`. Mode/tone/purpose initialize the
Humanizer controls; locked keywords are read by the backend when a request
does not supply its own. The Groq key is write-only: API keys are not shown
in logs or responses (only `groq_key_set` is returned). The legacy
`target_score` key stays loadable for old files but is not used as a
production stopping threshold and is no longer shown in the UI. Calibration
is a manual log only; the local pattern signal is never scaled to external
detector percentages.

SQLite `data/phrasia.db` stays local (documents, versions, references,
feedback, calibration log). The only outbound calls are Groq requests when
Groq mode is used.

## Tests

`pytest`, `npm run typecheck`, `npm run build`. Tests fake or disable Groq
and make no real network calls.

## Honest limits

The local pattern score is not a commercial AI-detector score. No system can
guarantee that every detector will classify text as human; results are a
writing aid and disclosure rules still apply.
