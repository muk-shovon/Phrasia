# Edit levels 1-10

Levels replace the three legacy strengths (`light` / `standard` / `deep`) as
the product control. Each level is an explicit edit contract in
[`configs/levels.yaml`](../configs/levels.yaml), not a prompt adjective:

| Level | Label | Max sentences restructured | Lexical substitution target | Clause reordering | Burstiness target (CV) | Shipped |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Minimal | 0% | 1% | none | 0.15 | yes |
| 2 | Light copyedit | 10% | 3% | none | 0.18 | yes |
| 3 | Clear | 25% | 5% | none | 0.22 | yes |
| 4 | Natural | 40% | 8% | limited | 0.26 | yes |
| 5 | Standard (default) | 55% | 10% | limited | 0.30 | yes |
| 6 | Rewrite | 70% | 14% | limited | 0.34 | yes |
| 7 | Strong | 80% | 18% | allowed | 0.38 | yes |
| 8 | Deep | 90% | 22% | allowed | 0.42 | yes |
| 9 | Maximum | 100% | 28% | allowed | 0.46 | **no** |
| 10 | Experimental | 100% | 34% | allowed | 0.50 | **no** |

Each entry also carries the machine-readable parts the engine enforces:
`allowed_rules`, `allowed_structural_ops`, `forbidden` transformations,
`restructure_bias`, `meaning_damage_threshold` and `min_fact_recall`.
The local engine filters its rule/operation lists by the level and reverts
sentences outside the deterministic level budget to their original wording
(punctuation-only fixes, e.g. dash/quote normalization, survive level 1).
The Groq prompt receives the same numbers as a brief
(`LevelSpec.prompt_brief()`); facts, names, numbers and protected spans
always win over the targets. Legacy strength names still work and map to
levels (light→2, standard/medium→5, deep/heavy→8, see
`backend/levels.py:for_strength`).

## Measured monotonicity and meaning safety

`python -m eval.levels --config configs/baseline.yaml --limit 40` (local
provider, 40 dev rows, 2026-12-16) measured change on the *output text*, not
on engine intent: insertion/deletion share for "restructured", token
`replace` share for lexical substitution, sentence-length CV for burstiness,
and fact-ledger recall for meaning damage (`1 - recall`).

| Level | Restructured | Substitution | Burstiness CV | Fact recall | Meaning damage | Hard-violation rate |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 0.000 | 0.000 | 0.262 | 1.000 | 0.0000 | 0.000 |
| 2 | 0.029 | 0.001 | 0.264 | 0.999 | 0.0010 | 0.025 |
| 3 | 0.075 | 0.021 | 0.267 | 0.998 | 0.0020 | 0.050 |
| 4 | 0.132 | 0.023 | 0.270 | 0.998 | 0.0020 | 0.050 |
| 5 | 0.220 | 0.037 | 0.273 | 0.998 | 0.0020 | 0.050 |
| 6 | 0.253 | 0.051 | 0.275 | 0.998 | 0.0020 | 0.050 |
| 7 | 0.345 | 0.054 | 0.289 | 0.998 | 0.0020 | 0.050 |
| 8 | 0.390 | 0.047 | 0.298 | 0.998 | 0.0020 | 0.050 |
| 9 | 0.443 | 0.053 | 0.303 | 0.997 | 0.0030 | 0.075 |
| 10 | 0.443 | 0.053 | 0.303 | 0.997 | 0.0030 | 0.075 |

Monotonicity **passes** within tolerance (restructured rate, substitution
rate and burstiness CV do not fall between adjacent levels by more than the
measurement tolerance). Measured change stays well under the configured
targets — the targets are ceilings the engine budget enforces on sentences,
and the local engine simply does not restructure as much as the ceiling
allows. Meaning damage stays small and rises gently with level; the highest
measured hard-violation rate is 7.5% (levels 9-10), below the 10% shipping
gate in `eval/levels.py`.

### Why levels 9-10 are still not shipped

The local curve does **not** show meaning breakage at 9-10, but shipping
them would still be premature:

1. The Groq path at those levels is **unmeasured** (free-plan quota
   unavailable during this work). A level is only shipped when both paths
   have been measured.
2. Level 10 produced **no measurable change over level 9** in the local
   sample, so it offers no distinct contract yet.

Both levels remain defined, selectable in the evaluator
(`allow_unshipped_level`), and refused by the public API/UI
(`GET /api/levels` returns shipped levels only). `humanize(level=9)` raises
unless `allow_unshipped_level=True` is passed explicitly.

## Long documents: 5,000 words with chunking

The per-request cap is now **5,000 words**. Documents longer than the chunk
size (default 1,200 words, `PHRASIA_CHUNK_WORDS`) are split at paragraph
boundaries (oversized paragraphs split on sentence boundaries). Each chunk
carries the previous paragraph(s) as read-only context
(`chunk_overlap_paragraphs`, default 1) and shares one fact ledger across
the document: names, numbers and protected facts observed in earlier chunks
are passed forward as locked keywords, so terminology stays consistent.
Chunk outputs are joined once (context is never re-emitted), and each chunk
reports paragraph-level partial text through the job stream.

### Measured latency (local provider, level 5, 2026-12-16)

`python -m eval.latency --provider local` — one timed run per size on this
machine, documents assembled from the eval corpus:

| Target | Actual words | Median = single sample | Chunks | Fact recall |
| --- | --- | --- | --- | --- |
| 1,000 | 1,009 | 1,484 ms | — (below chunk size) | 1.000 |
| 3,000 | 3,010 | 4,343 ms | 3 | 1.000 |
| 5,000 | 4,996 | 6,923 ms | 6 | 0.990 |

These are single measured samples (`runs/latency/report.md`), not estimates
for other hardware, and they say nothing about Groq latency, which was not
measured. Re-run the command to reproduce them.

## Durable jobs and SSE streaming

Rewrite jobs no longer live in process memory. The queue is the existing
SQLite database (`job_queue` + append-only `job_events` tables in
`backend/db/repository.py`):

- **Durable:** a job row survives a process restart. On startup,
  `jobs.start_workers()` requeues anything left in `running` and dispatches
  queued work.
- **Configurable workers:** `PHRASIA_MAX_WORKERS` (default 2),
  `PHRASIA_MAX_ACTIVE_JOBS` (default 8, beyond which requests get 429),
  `PHRASIA_JOB_ATTEMPTS` (default 3 retries for unexpected errors).
- **Idempotency:** send an `Idempotency-Key` header when creating a job;
  the same key for the same owner returns the original job id instead of
  creating a duplicate. The UI generates one key per submission.
- **Cancellation:** `DELETE /api/humanize/jobs/{job_id}`. Queued jobs are
  cancelled immediately; running jobs stop at the next progress/partial
  checkpoint and end in status `cancelled`.

`GET /api/humanize/jobs/{job_id}/events` streams server-sent events
(progress, partial text, retry, done/error/cancelled). It is
reconnect-safe: every event carries a sequence id, and a client reconnects
with `Last-Event-ID` (header or `?last_event_id=`) to replay only the
events it missed, with no duplicates. The UI client reads the stream with
`fetch` (so the bearer token can be attached), shows partial text as chunks
complete, and falls back to polling the job resource if the stream closes
early. End-to-end coverage: `tests/test_phase3_jobs.py`.
