# Working protocol

> "Natural, meaning-safe rewriting with an honest style signal."

This protocol governs every phase from now on. Meaning-safety beats detector
score every time: if a change raises the hard-violation rate, it is reverted
or fixed before proceeding — no style/proxy gain overrides that.

## Per-phase cycle

1. **Plan first (posted before implementation).**
   - Files to touch (create/modify), and explicit non-goals.
   - Risks: regressions, data/config/provider unknowns, rollback path.
   - Metrics to watch, named before running anything: hard-violation rate
     (blocking), fact recall/precision, soft-violation rate, style-signal
     p(human) on dev, fallback/error rates, latency p50/p95; plus the
     phase-specific metric (e.g. monotonicity for levels, queue depth for
     jobs).
2. **Implement in small commits.** One logical change per commit, green
   tests at each commit. No commit lands while the hard-violation rate is
   known to have risen; fix or revert first.
3. **Evaluate and compare.** Run the harness on the affected scope (smoke
   for quick checks; baseline/dev for claims) and attach the
   `python -m eval.compare <previous-run> <new-run>` output — paired
   bootstrap CIs by prompt id — to the phase report. Never quote a delta
   without its interval's n and provider mode.
4. **Phase report.** What changed (by commit), numbers before/after with
   CIs, regressions found and how they were handled, open questions.
   Docs/changelog updated in the same phase.
5. **Stop for approval.** No next phase starts until the report is reviewed
   and approved. Blockers (quota, missing data/compute, gate failures) are
   reported as blockers, not worked around with simulated numbers.

## Current baseline (2026-12-17)

Phases 0–5, cross-cutting hardening, and positioning were built before this
protocol, as one uncommitted stack on `logics` (HEAD `12a4cb3`, 87 status
entries including untracked phase directories). Last verified state: 664
tests passing, smoke gate passing, style-signal and latency numbers as
recorded in `docs/HONESTY.md` / `docs/LEVELS.md`.

Before the next phase, that stack needs a commit baseline so future phases
can be small, reviewable commits. Files interleave phases (e.g.
`humanizer.py` changed in Phases 2, 3, and 5), so historical reconstruction
into per-phase commits may not build at intermediate steps. The pragmatic
options are: (a) one clearly-labelled baseline commit for the accumulated
stack, then small commits from the next phase on; or (b) best-effort
phase-scoped commits accepting that some intermediate states are not
green. **No further phase work starts until this is decided.**
