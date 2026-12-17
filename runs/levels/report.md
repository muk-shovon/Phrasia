# Edit levels: measured meaning-safety curve

Run at 2026-12-16T06:18:52.073212+00:00 with ``local`` provider
on 40 dev rows.

| Level | Restructured | Substitution | Burstiness CV | Fact recall | Meaning damage | Hard rate | Ship? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 · Minimal | 0.000 | 0.000 | 0.262 | 1.000 | 0.0000 | 0.000 | yes (ship) |
| 2 · Light copyedit | 0.029 | 0.001 | 0.264 | 0.999 | 0.0010 | 0.025 | yes (ship) |
| 3 · Clear | 0.075 | 0.021 | 0.267 | 0.998 | 0.0020 | 0.050 | yes (ship) |
| 4 · Natural | 0.132 | 0.023 | 0.270 | 0.998 | 0.0020 | 0.050 | yes (ship) |
| 5 · Standard | 0.220 | 0.037 | 0.273 | 0.998 | 0.0020 | 0.050 | yes (ship) |
| 6 · Rewrite | 0.253 | 0.051 | 0.275 | 0.998 | 0.0020 | 0.050 | yes (ship) |
| 7 · Strong | 0.345 | 0.054 | 0.289 | 0.998 | 0.0020 | 0.050 | yes (ship) |
| 8 · Deep | 0.390 | 0.047 | 0.298 | 0.998 | 0.0020 | 0.050 | yes (ship) |
| 9 · Maximum | 0.443 | 0.053 | 0.303 | 0.997 | 0.0030 | 0.075 | no (local curve passes but the Groq path is unmeasured at this level) |
| 10 · Experimental | 0.443 | 0.053 | 0.303 | 0.997 | 0.0030 | 0.075 | no (no measurable change over level 9; local curve passes but the Groq path is unmeasured at this level) |

Monotonicity: pass

- restructured rate: pass
- lexical substitution: pass
- burstiness CV: pass

Meaning damage is ``1 - fact recall`` from the local fact ledger. It is a
lower bound on semantic drift, not a full entailment check; embedding/NLI
adapters remain disabled unless configured.

Recommended shipped levels: [1, 2, 3, 4, 5, 6, 7, 8].
Configured shipped levels: [1, 2, 3, 4, 5, 6, 7, 8].
