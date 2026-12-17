# Measured rewrite latency (real runs only)

- Measured at: 2026-12-16T06:17:10.064976+00:00
- Provider requested: `local` (actual modes: ['rule']); level 5.
- Corpus rows used: 180 (dev split).

| Target | Actual words | Samples | Median | p95 | Chunks | Output words | Fact recall |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1000 | 1009 | 1 | 1,484 ms | 1,484 ms | n/a | 935 | 1.000 |
| 3000 | 3010 | 1 | 4,343 ms | 4,343 ms | 3 | 2933 | 1.000 |
| 5000 | 4996 | 1 | 6,923 ms | 6,923 ms | 6 | 4909 | 0.990 |

These numbers come from the runs above on this machine and provider; they
are not estimates for other hardware or for the Groq free plan. Re-run
`python -m eval.latency` to reproduce them.
