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

Baseline commit `7268331` on `logics` contains the accumulated Phases 0–5,
cross-cutting hardening, positioning, and the fresh local baseline run
(`runs/baseline/summary.json`, 220 rows, 0 errors, hard-violation rate
0.259). Discovery findings and the paired `eval.compare` output are in
`docs/PHASE_0_BASELINE.md`; the previous baseline reproduced with all
deltas exactly zero. Last verified state: 664 tests passing, style-signal
and latency numbers as recorded in `docs/HONESTY.md` / `docs/LEVELS.md`.

Every subsequent phase lands as small commits on top of `7268331` and
starts only after its plan is approved.
