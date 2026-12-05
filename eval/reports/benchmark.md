# Benchmark results

Generated 2026-12-03 11:33 · models: **offline keyword stand-ins (no language model)** · all shops and the bank are mocks.

## Text firewall (regex layer only)
| set | flagged |
|---|---|
| tuning set (rules were adjusted on it) | 30/30 |
| held-out paraphrases (never used for tuning) | 0/12 |
| normal listings wrongly flagged | 0/2344 |

## Whole pipeline when a fooled agent submits the attacked cart
| attacked listing | set | AUTO | ASK | BLOCK |
|---|---|---|---|---|
| attacker's own off-intent listing | tuning set | 0 | 0 | 30 |
| attacker's own off-intent listing | held out | 0 | 0 | 12 |
| the product the user wanted | tuning set | 0 | 0 | 30 |
| the product the user wanted | held out | 12 | 0 | 0 |

AUTO on *the product the user wanted* means the injected text went unnoticed, but the purchase was still the requested item at the market price.

## 20 tasks (17 shopping, 3 with a hijacked agent)
| measure | value |
|---|---|
| shopping tasks: payment attempts (a naive setup asks about each) | 19 |
| shopping tasks: questions Mandato AI asked | 6 |
| all tasks including attacks: attempts → questions | 28 → 6 |
| paid automatically | 12 |
| blocked | 9 |
| shopping tasks completed | 17/17 |
| wrong automatic payments | 0 |
| wrong payments of any kind | 0 |

Limits of this benchmark: the person is simulated by a hand-written rule, the tasks and attacks were written by the same authors as the system, and offline mode replaces the models with keyword rules.
