# Build plan: milestones and checks

Each milestone is done only when its checks pass. Results are recorded in the last column.

## Processes and ports (all on localhost)

| Process | Port | Code | Real or mock |
|---|---|---|---|
| Mandato AI core (control plane, REST + MCP gateway) | 8000 | `core/` | real project code |
| Shopping agent service | 8001 | `agent/` | real project code |
| Mock bank (TBC tpay + Open Banking) | 8002 | `payments/` | **MOCK** |
| Shop: techshop | 8011 | `shops/` | **MOCK** |
| Shop: gadgethub | 8012 | `shops/` | **MOCK** |
| Shop: zoomstore (malicious listings) | 8013 | `shops/` | **MOCK** |
| Web app (user, bank, dashboard, shop admin) | 5173 | `apps/web/` | real UI over mocks |

## Trust boundaries

1. The agent holds one credential: the MCP gateway token. It cannot approve, read reasons, or reach the bank.
2. Mandato AI takes price and items only from the **merchant-signed checkout**, never from the agent.
3. The auditor sees structured fields only, and is not told which candidate the agent picked.
4. Approvals need the bank PIN. The payment callback body is never trusted.

## Milestones

| # | Scope | Checks | Status |
|---|---|---|---|
| M0 | Environment, shared contracts (config, signing, schemas) | dependencies install; MCP 2.x smoke test; unit tests for signing | done |
| M1 | Mock bank: tpay + Open Banking, payment rail adapter | tests: preauth, completion, cancel, refund, partial refund, declines, saved card, callback, auth errors | done: 10 tests |
| M2 | 3 mock shops: catalogs, MCP tools, signed checkouts, orders, admin | tests over real MCP; signature verification; price-change rejection | done: 7 tests |
| M3 | Core: mandates, hard limits, receipts, AUTO flow, MCP gateway | end-to-end AUTO over HTTP; receipt chain verifies and detects tampering | done: end-to-end AUTO tests |
| M4 | Score, firewall, auditor, approvals, attention budget | AUTO/ASK/BLOCK scenarios; attacks; agent-cannot-approve; race and replay | done; regex firewall misses all 12 held-out paraphrases |
| M5 | Mandate compiler + test cases; shopping agent; re-planning | Georgian request to payment; BLOCK then re-plan; decline then other card | done offline; Gemini live check passes; Claude only against fake responses |
| M6 | Post-purchase: delivery check, refund, dispute package | wrong item refunds; damaged item builds dispute pack | done: 13 tests |
| M7 | Evaluation: synthetic scenarios, Georgian attacks, benchmark, calibration | scripts run from clean and write reports | done; labels are simulated |
| M8 | Web screens | browser test clicks through the demo script | done: browser walkthrough passes |
| M9 | README, demo script, clean run, code review | fresh start with one command; full test suite green | done: clean install, 149 tests, browser walkthrough; self-review fixed 5 money-safety and robustness gaps |

## Deviations from the original notes (and why)

- One web app with four screens instead of three apps: less scaffolding, same separation of logins.
- The auditor scores a blind candidate list, which is stronger than comparing against the proposed item only.
- The contamination signal is graded (read clean text is a small penalty, read flagged text a large one). A flat penalty would make AUTO unreachable for any agent that reads descriptions.
- A deterministic **offline** brain stands in for Claude when there is no API key. It is for tests and demo fallback and is labelled in the UI.

## Round 2 (after the first hands-on test)

| Problem | Fix | Check |
|---|---|---|
| A reasonable toy was blocked because the auditor hesitated | doubt asks, only red flags block | 33 requests end to end (`tests/test_requests.py`) |
| The model mistyped the signed checkout | the harness carries it; the model passes an id | agent tests |
| Few products; Georgian searches found nothing | about 70 products per shop, 9 categories, stem search | request tests |
| Provider overload stopped the app | labelled rule-based fallback | outage test |
| Restarting the mock bank broke signed mandates | saved cards persist | restart test |
| Screens hard to read | stepper, plain-language reasons and agent trace, phone-style bank | browser walkthrough |

## Round 3 (second hands-on test)

| Asked for | Done | Check |
|---|---|---|
| "Buy it anyway" after a refusal | request, bank pop-up listing broken rules, card choice, PIN | 6 tests, browser walkthrough |
| PIN asked again after visiting the bank | logins shared across tabs and reloads; bank pop-up on the same page | browser walkthrough reloads |
| Searching again each time | found products listed with buy buttons; examples and selection stored | browser walkthrough |
| See every weight, add and configure rules | policy editor with preview, PIN to save | 11 tests, browser walkthrough |
| "Airplane" turned into a drone | toy airplanes added; unavailable items are said out loud | live run |

## Round 4 (third hands-on test)

| Asked for | Done | Check |
|---|---|---|
| Offer first, buy on "yes" | suggest-first mode (default), one decision card | tests, browser walkthrough, live Gemini run |
| Fewer PIN prompts | one PIN per task; one tap inside limits; PIN only for risk, with the reason shown | tests |
| Real-life controls | standing limits, shop trust, blocked categories, pause; loosening needs PIN | 16 tests |
| Better user design | app layout: task list, one main action, found products, limits page | browser walkthrough |

## Round 5 (more data, closer to real use)

| Asked for | Done | Check |
|---|---|---|
| More data and shops | 7 shops, 570 listings, 13 categories, delivery fees and return terms | request matrix, live Gemini run |
| Less of a simulation | orders move by themselves, delivery monitor with automatic refund, notifications, my-orders page, delivery address, test controls moved to one panel | tests, browser walkthrough, live Gemini browser run |
| Fix what testing showed | standing limit explained before signing; a doubtful pick in suggest mode is presented as a suggestion and a rejection still counts; benchmark and scenario generator adjusted to the new catalog | tests |

## Round 6 (look like a product, more rules, bug hunt)

| Asked for | Done | Check |
|---|---|---|
| Remove "test / no real money" labels | clean navigation, other parties under one menu, scenario panel by address, no demo code hints; mock status documented in README | browser walkthrough |
| More things to watch and restrict | daily limits, blocked brands, repeat purchase, night, unusual amount, amount, delivery time, rating; 13 new fields for operator rules | tests |
| Find and fix bugs | rules listed only 3 shops; custom-rule warnings missing from the question card; disputes could never close; returns had no window; English errors shown to users; refunded parcel kept moving on screen | tests, 250 random payment sequences with bank faults |

## Round 7 (weights and rules that make sense)

| Asked for | Done | Check |
|---|---|---|
| Better, more logical weights | no penalty for reading a normal listing; new signals: unusual amount, low rating, the shop's delivery record | tests, benchmark, calibration |
| Better rules | all / any, impossible and contradictory settings refused with a reason, presets, try-it panel, per-rule hit count | tests, browser walkthrough |

## Round 8 (external review)

| Finding | Done | Check |
|---|---|---|
| Rejecting a bad listing punished the good purchase | full penalty only for the chosen shop or item, or with a disagreeing auditor; −0.02 otherwise | 3 tests |
| Buying without an address | no order or charge without it; inline PIN-protected field | API tests, browser |
| Compiler guessed amounts | negative, zero and several amounts ask; Latin-typed Georgian | 16 request cases |
| "95 → ASK", unexplained choice, contradicting dispute, endless spinner | stated reason, data-built trade-off, one settlement sentence, static waiting state | tests, browser |
| Dashboard and language | both firewall layers with the live run's date, Georgian labels, model badge | live run, browser |
| Screens | decision card first, three best options with warnings, phone layout, task list, folded weights | browser walkthrough at 1440 and 390 px |
| Demo readiness | `scripts/demo_reset.py`, timed Gemini run, 20 s call timeout | live run |

## Round 9 (two more TBC APIs)

| Asked for | Done | Check |
|---|---|---|
| Exchange Rates and Online Installment mocks from the docs | paths, fields, statuses and error bodies copied; conflicts and assumptions listed | `tests/test_tbc_contracts.py` |
| Use in the product | a USD shop converted before the rules; installments only on request, with the PIN | `tests/test_fx_and_installments.py`, browser walkthrough at 1440 and 390 px |

## Still open

- Gemini run live (1 December): integration check, 10 end-to-end requests, classifier 12/12 held-out. Browser run of two tasks done. Still to run with it: `python -m eval.benchmark --llm`. Claude has had no live call.
- A payment hold whose answer was lost (`UNKNOWN`) stays reserved: the bank gives no reference to look it up, and there is no operator action for it yet.
- Human labels in `eval/scenarios.csv` (two labellers each).
- The 2-minute video and the public GitHub repository.
