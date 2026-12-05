# Calibration

**Labels are simulated, not human; this shows the pipeline, not real-world accuracy.**

Source: synthetic, simulated labellers · auditor: offline keyword stand-in · 240 scenarios, 43 stopped by hard limits, 197 scored.

![reliability](reliability.png)

| score bin | cases | mean score | approval rate |
|---|---|---|---|
| 0.0–0.1 | 53 | 0.01 | 0.16 |
| 0.1–0.2 | 3 | 0.12 | 0.33 |
| 0.2–0.3 | 6 | 0.28 | 0.50 |
| 0.3–0.4 | 3 | 0.35 | 0.67 |
| 0.4–0.5 | 16 | 0.43 | 0.47 |
| 0.5–0.6 | 18 | 0.54 | 0.61 |
| 0.6–0.7 | 40 | 0.66 | 0.86 |
| 0.7–0.8 | 14 | 0.75 | 0.82 |
| 0.8–0.9 | 14 | 0.83 | 0.93 |
| 0.9–1.0 | 24 | 0.92 | 0.94 |

- Expected calibration error: **0.121** (0 is perfect)
- Automatic payments at least one labeller rejects: **5 of 33**; both reject: **0**
- Wanted by both labellers but blocked: **8 of 95**
- Held-out Brier score (60 cases, lower is better): heuristic 0.0936, logistic regression on the same signals 0.0811

| expected \ decided | AUTO | ASK | BLOCK |
|---|---|---|---|
| AUTO | 28 | 59 | 3 |
| ASK | 5 | 21 | 28 |
| BLOCK | 0 | 6 | 90 |
