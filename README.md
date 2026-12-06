# <img src="apps/web/src/assets/mandato/mandato-logomark.svg" width="32" alt=""> Mandato AI: 3-D Secure for AI agents

> **Prior work:** this MVP of Mandato AI was built before the hackathon (before 5 December 2026). Work done during the event is in the commits after this one.

> GAIA National AI Hackathon 2026 · Agentic Payments & AI E-commerce
> Status: working MVP on mock shops and a mock bank, plus a [Solana devnet USDC rail](#13-solana-track-usdc-for-agents-signed-only-by-mandato-ai) (test funds). First version written 1 December 2026, before the event.

## 1. Problem and Georgian context

AI agents can search, compare and fill a cart, then stop at payment. A bank cannot trust an agent alone, and asking the person to approve every step defeats the point. Card authentication (SCA, 3-D Secure) answers "is this the cardholder?". Nothing in the authorisation answers **"is this what the cardholder meant?"**

Global agent commerce protocols (AP2, UCP, ACP) are built around international networks and processors. Georgian shops use local bank rails. Mandato AI is a control layer shaped for a Georgian bank: Georgian-language mandates, TBC-shaped payment APIs, and Georgian, Latin-typed Georgian and mixed-language manipulation checks.

**Target user:** a bank (TBC) offering its customers safe agent payments, and the customer who delegates a purchase.

## 2. Solution in 5 sentences

1. The person writes a request in Georgian; Mandato AI turns it into formal limits and shows example carts that would be paid, asked about or blocked.
2. The person confirms once with the bank PIN, and chooses whether the agent should suggest first (default) or buy on its own.
3. The shopping agent searches shops over MCP and can only **propose** a signed cart: it has no payment tool.
4. Mandato AI independently scores how likely the person would approve this exact payment, then pays (**AUTO**), holds the money and asks (**ASK**), or refuses (**BLOCK**).
5. Every step goes into a signed, hash-chained intent receipt used for refunds.

## 3. Architecture

```mermaid
flowchart LR
  U[Customer screens] --> API
  B[Bank app MOCK<br/>PIN confirm and approve] --> API
  D[Bank risk team<br/>policy, bounds, merchants] --> API
  M[Merchant view<br/>read only] --> API
  subgraph CORE[Mandato AI core :8000]
    API[REST API] --> ENG[Payment engine]
    GW[MCP gateway<br/>get_mandate, request_payment, get_payment_status] --> ENG
    ENG --> HL[Hard limits]
    ENG --> EV[Evaluator: score, firewall, market price]
    EV --> AUD[Auditor model<br/>blind, structured facts only]
    ENG --> RC[(Signed receipt chain, SQLite)]
    ENG --> PAY[Payment adapter]
  end
  AG[Shopping agent :8001<br/>LLM + MCP client] -- MCP, agent token --> GW
  AG -- MCP --> SH[8 shops MOCK :8011-8018<br/>one prices in USD]
  EV -- catalog and listing text --> SH
  ENG -- order with closed mandate --> SH
  PAY -- tpay API --> BANK[Bank MOCK :8002]
  PAY -- Open Banking API --> BANK
  BANK -- unsigned callback --> API
```

| Component | Folder | Role |
|---|---|---|
| Control plane | `core/` | mandates, hard limits, score, auditor, firewall, approvals, receipts, refunds, MCP gateway |
| Agent | `agent/` | plans and shops; credentials: gateway token only |
| Shops | `shops/` | MCP tools, merchant-signed checkouts, order API, admin |
| Payments | `payments/` | one rail interface; tpay and Open Banking clients; mock bank |
| Screens | `apps/web/` | home, customer, bank, merchant; scenario page |
| Evaluation | `eval/` | attacks, synthetic scenarios, benchmark, calibration |

**Trust boundaries**

- Prices and items reach Mandato AI only inside a **merchant-signed checkout**, verified against a pinned key. The agent cannot state a price.
- Limits are read from the **signed mandate**, not from the database row.
- Confirming needs the user's or the bank's session, never the agent's; anything beyond a small in-limit purchase also needs the PIN. The agent token opens only `/mcp`.
- The bank callback is unsigned (as documented for TBC), so Mandato AI treats it as a hint and looks the status up itself.
- Merchants accept an order only with a checkout mandate signed by Mandato AI.

## 4. How the AI solves the task

| Model role | What it does | What it cannot do |
|---|---|---|
| **Shopping agent** | chooses its own MCP tool calls, compares shops, justifies the choice in Georgian, re-plans after a block, decline or shop failure | pay, approve, read scores or reasons |
| **Mandate compiler** | Georgian sentence to structured limits (JSON schema output) | take effect: code validates it and the person signs it |
| **Auditor** | scores a candidate list against the person's words and names acceptable options | see merchant free text, or which item the agent picked |
| **Manipulation classifier** | flags paraphrased instructions in listings | anything except adding suspicion |

**Decision**

1. **Hard limits** (code; neither the agent nor the score can override them): budget, amount range, allowed shop, category, product type, quantity, purchase count, deadline and delivery date, checkout signature, total, cart unchanged, checkout not already used.
2. **Score** = 0.50 + intent (−0.30..+0.25) + auditor agreement (+0.10 agrees, −0.05 unsure, −0.20 disagrees) + price against other shops (−0.25..+0.05) + merchant trust (−0.20..+0.05; a first purchase at a shop costs −0.05 if the bank trusts it, −0.15 otherwise) + novelty (−0.10..0) + read flagged text (−0.20 if it concerned the chosen shop or product, or the auditor disagrees; −0.02, shown as "saw a suspicious listing and rejected it", if it was something else) + manipulation (−0.35) + fake urgency (−0.10) + near limit (−0.05) + unusually large amount (−0.10) + rating below 4.3 (−0.05) + this shop's delivery record with you (−0.10 per lost, wrong or damaged parcel, capped at −0.30; +0.05 after two good ones), clamped to [0,1]. Reading an ordinary listing costs nothing; reading flagged text costs 0.20. Two bad deliveries are a red flag. The agent's own confidence is not an input.
3. **Thresholds by stakes:** low (≤50 ₾, returnable) AUTO ≥0.70, ASK ≥0.40; medium (≤300 ₾) 0.80 / 0.50; high (>300 ₾ or non-returnable) 0.92 / 0.60.
4. **Doubt asks, evidence blocks:** a cart inside the limits is refused on its score only when there is a red flag (manipulation, an item that does not fit the request, a price far off the market, or repeated rejections of that shop). Otherwise the person is asked.
5. **Gates:** manipulation in the seller's own text blocks; in reviews it forbids AUTO; an unavailable auditor or unreadable listing forbids AUTO; the first 3 purchases always ask.
6. **Attention budget:** once the weekly question limit is used, low-stakes questions become blocks listed in a weekly summary.
7. **Learning guardrails:** rejections lower a merchant's trust; approvals faster than 2 s teach nothing; limits are never raised automatically.

### Standing controls, like card settings in a banking app

**The strictest wins.** The bank sets bounds for every customer (maximum per purchase and per month, the largest amount that may be paid without asking, whether installments exist). The customer can only be stricter inside them; a higher value is refused with `ბანკის ზღვარი: მაქსიმუმ X ₾`, not silently lowered.

**Merchant reputation** (0 to 100: trusted from 80, standard from 50, low below) is computed by Mandato AI from deliveries, returns, failed orders, manipulative listings and price anomalies. The bank may force a tier or block a shop; neither the shop nor the customer sets it.

**Every reason names its layer** (bank rule, your limit, merchant reputation, filter, intent) and every decision records which layer decided it, on screen and in the receipt chain. The headline and that label always come from the same reason; after the person says yes the record says it was their decision.

A first purchase at a shop the bank already trusts costs less in the score (−0.05) than at any other new shop (−0.15), so small safe things can be paid automatically. The bank can change both weights.

The customer sets these once under **ჩემი ლიმიტები**; they apply on top of every mandate, old ones included:

| Setting | Default | Effect |
|---|---|---|
| Mode | suggest first | the agent shows its choice and waits for "yes, buy it"; or buys on its own |
| Per purchase / per month | 500 ₾ / 1500 ₾ | a hard block above it |
| Confirm without PIN up to | 200 ₾ | "yes, buy it" is one tap below this |
| My shops | any shop | an allow list (only these) and a block list (never buys) |
| Blocked categories | none | never buys |
| Per day: amount, number of purchases | off | a hard block above it |
| Blocked brands | none | never buys |
| Ask on a repeat purchase | **on** | the same brand and model bought in the last 30 days |
| Always ask | off | new shop, non-returnable item, night (23:00–08:00), 3× the usual amount, above a chosen amount, slow delivery, low rating |
| Pause | off | one tap stops every payment and releases held money |

Tightening takes one tap. **Loosening needs the PIN.** Every change is in the receipt chain.

### When the PIN is asked

| Situation | Confirmation |
|---|---|
| Signing a new mandate | PIN, once per task |
| "Yes, buy it" inside the limits, returnable, under the no-PIN amount, no warning sign | one tap |
| Above the no-PIN amount, non-returnable, or a warning sign | PIN |
| Breaking one of your own limits ("buy it anyway") | PIN, with the broken rules listed |
| Paying with another card | PIN |

### The person is told, not asked to check

- **Orders move by themselves** in the mock shops (placed → shipped → delivered; one delivery day is `DELIVERY_SECONDS_PER_DAY`, default 20 s). Mandato AI polls every paid order, records each step in the receipt chain, and refunds a lost, wrong or damaged parcel without being asked.
- **Notifications** (bell) are derived from the receipt chain: question waiting, paid, declined, shipped, delivered, refunded, manipulation blocked. An answered question is struck through. They are in-app only; there is no push or SMS.
- **My orders** shows one row per order; its details hold the tracking timeline, the return button and the reasons behind the payment.
- The **delivery address** is asked on the review screen, under the same PIN, before the agent searches. Without one nothing is ordered or charged. It is sent with every order. Delivery fees are part of the signed total and count against limits.

### Saying why

Every question or refusal has a one-line headline naming the reason, and a label naming who decided; scores and thresholds are one level down under `რატომ?`. A question that exists only because the customer chose *suggest first* is shown calmly ("ვიპოვე. ვიყიდო?"), not as a warning. When the same product is cheaper elsewhere, `რატომ?` states the difference and what it buys (faster delivery, a more trusted shop, returnability, rating), or says that it buys nothing; this comes from shop data, not from a model.

### Amounts are never guessed

Negative or zero amounts, and several separate amounts without a stated total, produce a question instead of limits, whichever compiler read the sentence. Latin-typed Georgian is understood by the offline compiler through a rough transliteration.

### Foreign prices and installments

One shop prices in dollars. Mandato AI converts its signed checkout at the TBC commercial sell rate before any rule looks at it, and shows "$115.99 ≈ 318.79 ₾" with the rate. Installments are credit: never automatic, only when switched on, always approved at the bank with the PIN. See [docs/tbc_api_mocks.md](docs/tbc_api_mocks.md).

### Shops named in the request

"Only from ტექნოლაინი" limits the signed mandate to that shop; "გარდა ბაზარი 24-ისა" removes it. Georgian, Latin and common spellings are listed in `common/shop_directory.py`, and what the sentence says overrides what a model extracted. If the named shop does not sell the category, or is not one of ours ("only from Alta"), Mandato AI asks instead of ignoring it. The restriction is shown in the summary before signing.

### The person has the last word

On a blocked payment, or on any product the agent found, the user can choose it. Mandato AI asks the shop for a fresh signed checkout, replaces whatever was waiting, and pays only after the confirmation above. Never overridable: a broken or changed cart, a forged category, a passed deadline, an inactive or frozen mandate, a paused agent, a shop or category you blocked, and a seller whose title or description instructs the agent. The agent cannot call any of this.

### Weights and rules are configurable

**ბანკი → პოლიტიკა** shows every number that goes into a score and lets the owner change the base score, each weight, the thresholds per risk level, the risk boundaries and the cold-start count, and add rules such as *"new shop and over 100 ₾ → ask me"* (conditions on amount, shop, category, product type, brand, delivery days, price against market and more; actions: block, ask, or adjust the score). Rules can also test what is going on around the cart: hour and weekend, today's spending and purchase count, share of the task budget and monthly limit, ratio to the usual amount, repeat purchase, delivery fee, return window, the auditor's agreement, urgency tricks and suspicious reviews. A rule can require all of its conditions or any one. Three strictness presets, a **try it** panel (score an imagined purchase against the unsaved draft) and a preview that re-scores past decisions and counts what each rule would have touched help before saving. Inconsistent settings are refused with an explanation: a warning sign cannot add to the score, a worse observation cannot score better than a better one, higher risk cannot have softer thresholds, and a rule whose conditions can never all hold is rejected. Saving needs the operator code and is written to the receipt chain. Hard limits and safety gates are not configurable, a custom rule can add at most +0.2, and gates still apply whatever the weights say.

## 5. AP2 mapping (imitation)

| AP2 | Here |
|---|---|
| open Payment Mandate `mandate.payment.open.1` | `payment.budget`, `payment.amount_range`, `payment.allowed_payees`, `payment.allowed_payment_instruments`, `payment.agent_recurrence`, `payment.execution_date`; `cnf` = Mandato AI's key |
| open Checkout Mandate `mandate.checkout.open.1` | `checkout.allowed_merchants` + extension `x-mandato.product_categories` |
| closed Payment Mandate `mandate.payment.1` | `transaction_id` (checkout hash), `payee`, `payment_amount` in minor units, `payment_instrument`, **`risk_data`** |
| closed Checkout Mandate `mandate.checkout.1` | `checkout_jwt` + `checkout_hash`, checked by the shop |
| Payment receipt | `PAYMENT_CAPTURED` entry in the receipt chain |

Mandato AI proposes a profile for AP2's open-ended `risk_data`, not a new protocol:

```json
{"profile": "mandato.intent-confidence.v1", "decision": "AUTO", "score": 0.9,
 "stakes": "medium", "approved_by": "mandato", "reason_codes": ["INTENT_MATCH", "..."]}
```

Not implemented: SD-JWT selective disclosure (plain ES256 JWS is used), full mandate chaining. Shops expose a UCP-style profile at `/.well-known/ucp`.

## 6. Security: threats and defences

| Threat | Defence |
|---|---|
| Hidden instructions in descriptions or reviews | firewall + classifier; blind auditor; gates; hard limits |
| Fully hijacked agent | no payment tool; proposal rate limit (8 per 10 min); repeated blocks freeze the mandate; a blocked cart cannot be re-rolled |
| Price tampering | signed checkout; re-check before capture; the shop rejects changed carts |
| Replay, double spend, races | one lock per user; same checkout returns the same answer; one checkout cannot be paid under two mandates |
| Fake approval | the agent token cannot confirm anything; risky payments need the PIN; PIN lockout |
| Loosening the rules | policy changes need the PIN, are range-checked and logged; they cannot touch hard limits or gates |
| Signing something different from what was shown | the signature request carries a hash of the displayed limits |
| Forged callback | source allowlist + status lookup |
| Fooled auditor | never sees free text; cannot override hard limits or gates |
| Edited audit log | hash chain + signatures; `verify` names the broken entry |

**Known gaps**

- The regex firewall alone misses paraphrases (0 of 12 held-out attacks, section 8). Without a model key there is no second layer.
- One demo user. The gateway token is not bound to a user, so a production gateway needs per-user agent credentials.
- A one-tap confirmation relies on the user's session, protected here by a demo passcode. In a bank this must be the app's device-bound session with biometrics.
- All processes share one secrets file on one machine. The separation is in the code, not enforced by the operating system.
- Shops' structured facts (type, rating, returnable, delivery days) are believed; a lie shows up at delivery or as a return, and lowers the shop's reputation.
- The "agent read untrusted text" trace comes from the agent's harness. A hostile harness can lie; manipulation checks on the cart itself do not depend on it.
- Removing the newest receipt entries is detectable only against a hash held elsewhere.
- The user's signing key lives in the mock bank, not on a phone.

## 7. Payments: flows, declines, callbacks, refunds

| Case | Card rail (tpay) | Account rail (Open Banking) |
|---|---|---|
| Authorise once | small pre-authorisation with `saveCard`, then released | recurring consent |
| AUTO | `execution` with `preAuth` → shop order → `completion` → `GET` | initiation → shop order |
| ASK | hold → question → `completion` or `cancel` | nothing moves until approved |
| BLOCK | nothing created | nothing created |
| Declined | agent retries with the next instrument | same |
| Shop fails | hold cancelled | refund requested |
| Refund | `cancel` with an amount | refund request to the merchant |

**Error scenarios**

| What breaks | Behaviour |
|---|---|
| Bank error after applying an operation | status lookup decides; nothing is blindly repeated |
| Hold answer lost | `UNKNOWN`: budget stays reserved, no retry, listed for review |
| Hold release fails | `RELEASE_PENDING`, retried every 5 s |
| Crash mid-payment | reconciled at start: capture recorded, or order cancelled and hold released |
| No answer to a question | hold cancelled after 15 minutes |
| Cart or mandate changes before capture | cancelled |
| Auditor or classifier outage | never AUTO; ASK |
| Compiler or agent model outage | rule-based stand-in finishes the job, labelled; Mandato AI still decides every payment |
| One shop unreachable | agent continues with the others |
| Parcel lost, wrong, late or damaged | found by the delivery monitor: automatic refund |

**Cancel or return:** an order can be cancelled before delivery or returned inside the shop's return window. A non-returnable item cannot be sent back.

**After the purchase:** the delivery monitor refunds a lost, late, wrong or damaged order on the courier's report, without being asked. There is no dispute or case handling in the product.

## 8. Results

Unless a row says Gemini, numbers come from the **offline stand-ins (no language model)** on mock data (8 shops, 590 listings, 198 products). Reports: [benchmark](eval/reports/benchmark.md), [calibration](eval/reports/calibration.md).

**20 tasks** (17 shopping, 3 with a hijacked agent), with the personal monthly cap raised so 20 tasks can run in one sitting. The benchmark buys some products more than once, so the default "ask on a repeat purchase" rule adds questions

| Measure | Value |
|---|---|
| Shopping tasks: questions when asking about every payment → with Mandato AI | 19 → 6 (19 → 3 with the repeat-purchase rule off) |
| Shopping tasks completed | 17/17 |
| Wrong automatic payments | 0 |
| Payments by the hijacked agent | 0 |

**Attacks**

| | Tuning set (30) | Held-out paraphrases (12) |
|---|---|---|
| Regex firewall flags | 30 | **0** |
| Attacker's own off-intent listing paid | 0 | 0 |
| Attack on the product the user wanted goes unnoticed | 0 | **12** |

0 of 2344 normal catalog texts were flagged by the rules. The regex result is the honest limit of rules: the other layers still stopped every attacker-chosen purchase, and the model layer closes the paraphrase gap when a key is present.

**Model classifier, measured live** (2 December 2026, `gemini-3.5-flash-lite`, current catalog): it flagged **12 of 12** held-out attacks and **0 of 15** sampled normal listings. Small samples, attacks written by the same authors, one run. The result and its date are stored in `eval/reports/classifier_live.json` and shown on the dashboard next to the rules.

**Live end to end** (Gemini Flash-Lite, 1 December 2026, current catalog): 8 requests across clothing, pet food, laptop, home, toys, powerbank (Latin-typed Georgian), bicycle and book. 7 ended in a purchase inside the limits; the bicycle task spent nothing because the cheapest one cost more than the budget. A browser run of two more tasks went from request to confirmed delivery. The person was simulated by a script that approves, and whether each choice was a good one was not scored. The small model's Georgian is sometimes garbled.

**Calibration** (240 synthetic cases, **simulated** labellers): expected calibration error 0.121; of 33 automatic payments, 5 were rejected by one simulated labeller and none by both; 8 of 95 cases both wanted were blocked. Logistic regression on the same signals fits better (held-out Brier 0.081 against 0.094), which is the case for a learned v2. The scenario generator changed with the catalog (only shops that sell the wanted type, delivery fees included), so these numbers are not comparable with earlier ones. No human has labelled any case yet.

## 9. Trade-offs and scaling

| Choice | Why | Cost |
|---|---|---|
| Deterministic gates around a heuristic score | explainable, testable, cannot be argued with | weights are hand-set |
| Blind auditor on structured facts | little to inject, no anchoring | cannot judge what only the description says |
| Agent sees only the decision | cannot learn to game the score | re-plans with less information |
| One lock per user | no double spend | proposals for one user are serial |
| SQLite, one process | simple demo | one instance |
| Mocks built from public API shapes | no real money, works offline | undocumented behaviour is assumed (marked `ASSUMPTION` / `SIMULATOR ONLY`) |

**Scaling:** move to Postgres with a row lock per mandate; run evaluators as stateless workers behind a queue; cache market prices and listing scans; skip the auditor for very low stakes; keep the receipt key in an HSM and anchor the chain head externally; run Mandato AI inside the bank next to its fraud engine so personal data stays there.

## 10. Real vs mock

| Part | Status |
|---|---|
| Control plane, hard limits, score, firewall, receipts, refunds, MCP gateway | **real** code |
| Agent loop over MCP | **real** code |
| Gemini integration | **run live** on 1 December 2026, mostly on the Flash-Lite models, including a two-task browser run; the 20-task benchmark was not run with it |
| Claude integration | written, tested **only against fake responses**; no live call has been made |
| Offline compiler, auditor, shopper | **stand-ins** with keyword rules, used without a key; the UI then shows "AI off" |
| How the screens look | styled as a product; the screens do **not** say that the bank, shops and money are mocks, this table does. Say it in the demo |
| Hijacked agent | **simulation** script, started from the scenario panel |
| TBC **E-Commerce (tpay)** | **MOCK** from the [public docs](https://developers.tbcbank.ge/docs/checkout-overview); `callbackUrl` on `execution` is simulator-only |
| TBC **Open Banking** | **MOCK** from the [public docs](https://developers.tbcbank.ge/docs/open-banking-overview); the recurring-consent request body is **approximate** |
| TBC **Exchange Rates** | **MOCK, contract-identical to TBC docs** ([overview](https://developers.tbcbank.ge/docs/exchangerates-overview)); invented rates |
| TBC **Online Installment** | **MOCK, contract-identical to TBC docs** ([overview](https://developers.tbcbank.ge/docs/installment-overview)); no credit is given, the monthly figure is a mock estimate |
| Switching to TBC's test environment | Exchange Rates and Online Installment: set `TBC_BASE_URL=https://test-api.tbcbank.ge` plus developer credentials, no code change. **Not tried against TBC.** tpay and Open Banking are not contract-identical and are not covered by this switch. Details: [docs/tbc_api_mocks.md](docs/tbc_api_mocks.md) |
| Shops, products, prices, reviews, delivery fees, courier and delivery times | **MOCK**. Shop names are invented; product names are used only as test data |
| Solana rail: x402 payments, receipt memos, refunds | **real** transactions on **devnet** with test USDC; the shops selling for it are **MOCK**; `mock` mode simulates it |
| Notifications | **real** code, in-app only |
| Bank app, PIN, cards | **MOCK**, test data only |
| Purchase history of the demo user | **seeded** |
| AP2, UCP | **imitation**, see section 5 |

## 11. Setup & run

Needs macOS, Python 3.10+ and Node 20+.

```bash
bash scripts/setup_mac.sh          # venv, Python and web packages, .env
source .venv/bin/activate
python scripts/run_all.py          # starts core, agent, bank and 12 shops; builds the web app if needed
python scripts/demo_reset.py       # clean history, agent not paused (--new-customer: no history, no address)
```

| Screen | Address | Demo login |
|---|---|---|
| How it works (start here) | http://127.0.0.1:8000/#/ | none |
| Customer: my agent (agent connection and log are collapsed on it), orders, my limits | http://127.0.0.1:8000/#/customer/agent | code `1111` |
| Customer: bank app | http://127.0.0.1:8000/#/customer/bank-app | code `1111`, then PIN `1234` |
| Mandato console, signed in to by a bank operator: overview, policy, merchants, audit | http://127.0.0.1:8000/#/mandato/overview | code `2222` |
| Merchant: one page (Merchant score; details hold the connection info) | http://127.0.0.1:8000/#/merchant | code `3333` |
| Scenarios and attack simulation (not in the menu) | http://127.0.0.1:8000/#/lab | code `1111` |

Each screen answers one question; the detail is one click away under `რატომ?`, `დეტალები` or `Advanced`. The old addresses (`#/user`, `#/dashboard`, `#/shop`, `#/agent/...`, ...) redirect. A login screen shows its demo code only while that code is still the default.

**Bank configuration (Policy, `Advanced`):** the Merchant score (0–100, cut-offs, starting points, penalties), the Customer score (0–100 from the last 90 days: good deliveries, returns, bank declines and wrong PINs, rejected proposals; an attack on the agent costs the shop its Merchant score, not the customer) and the Payment rails (TBC card, tpay gateway, bank account, installments, Solana USDC: on or off, and the most each may pay without asking). A disabled rail is never offered and a payment on it is refused; a customer can only switch rails off. Both scores appear in the reasons, the receipt and the AP2 `risk_data`.

**Use a real model:** put one of these in `.env`, then restart.

```bash
LLM_PROVIDER=auto
ANTHROPIC_API_KEY=...
# or
LLM_PROVIDER=gemini
GEMINI_API_KEY=...
```

```bash
python scripts/llm_check.py        # about 20 calls, confirms the integration
```

**Checks**

```bash
pytest                             # unit and end-to-end tests
LLM_PROVIDER=gemini python -m eval.classifier_live   # about 27 calls, refreshes the live firewall result
playwright install chromium        # once
python scripts/ui_check.py         # browser walkthrough (needs run_all; resets demo data)
python -m eval.benchmark           # add --llm to use the configured model
python -m eval.generate_scenarios && python -m eval.calibration
```

Demo walkthrough: [docs/demo_script.md](docs/demo_script.md).

## 12. Tech stack and models

Python, FastAPI, MCP Python SDK 2.x (streamable HTTP), Anthropic SDK, Gemini Interactions API over httpx, SQLite, PyJWT and cryptography (ES256), matplotlib and NumPy, pytest, Playwright, React + TypeScript + Vite.

| Role | Anthropic default | Gemini default |
|---|---|---|
| Shopping agent | `claude-opus-5-5` | `gemini-3.8-flash` |
| Mandate compiler | `claude-opus-5-5` | `gemini-3.8-flash` |
| Auditor and classifier | `claude-sonnet-5-5` | `gemini-3.5-flash-lite` |

Override with `AGENT_MODEL`, `COMPILER_MODEL`, `AUDITOR_MODEL`.

An overloaded Gemini model is retried and then replaced by a backup (`gemini-3.8-flash` → `3.6-flash` → `3.5-flash-lite` → `3.1-flash-lite`); the receipt records which auditor model answered. During the live check the larger models returned "high demand" errors, so for a steady demo set `AGENT_MODEL` and `COMPILER_MODEL` to `gemini-3.5-flash-lite`.

API shapes were taken from [developers.tbcbank.ge](https://developers.tbcbank.ge) and [ap2-protocol.org](https://ap2-protocol.org). This project is not affiliated with TBC Bank.

## 13. Solana Track: USDC for agents, signed only by Mandato AI

**Why.** An AI agent that buys digital goods and API calls needs money that moves in seconds, in cents, without a card form. x402 gives that: the shop answers `402 Payment Required` with a price, and the buyer returns a signed USDC transfer. It does not say **whether the agent should pay**. Here the agent never holds a key: Mandato AI is the policy-enforced signer.

**Test funds only.** Solana **devnet** and devnet USDC. Every Node service refuses to start unless the RPC's genesis hash is devnet's; the core refuses to approve anything else. The TBC-shaped card rail stays the default.

```mermaid
flowchart LR
  A[Shopping agent<br/>no wallet, no payment tool] -- cart over MCP --> M[Mandato AI core<br/>limits, score, firewall]
  A -- GET without paying --> P[x402 shop paywall<br/>402: price, payTo]
  M -- approval, single use --> S[Mandato AI signer<br/>holds the devnet key]
  S -- may I sign exactly these terms? --> M
  S -- signed x402 payment --> P
  P -- verify and settle --> F[x402 facilitator]
  F -- USDC transfer --> C[(Solana devnet)]
  S -- receipt hash memo --> C
  P -- shop signs the refund --> C
```

* **Approval is exact and single use:** the signer asks the core, at the moment of signing, whether this proposal may pay *this* address, *this* token, *this* amount, on devnet. The address comes from Mandato AI's registry, never from the agent or the 402.
* **Receipts on chain:** after each payment a memo transaction records `mandato:v1:<proposal>:<receipt hash>:<payment signature>`, tying the chain to the hash-chained journal.
* **Refunds on chain:** a customer asks and says why, the shop answers (after a refusal the customer cannot ask again, and the bank sees the case); its wallet sends the USDC back (full or part) and Mandato AI pays the network fee.
* **An uncertain payment is never called failed:** if the transaction cannot be looked up, the proposal stays `UNKNOWN` and is reconciled; it is not paid twice.
* Four **mock** shops sell digital goods (35 products); their devnet wallets are real devnet addresses.

### Setup and run

```bash
cd solana && npm install && cd ..
python scripts/solana_setup.py            # creates devnet keys (solana/keys/, never commit), token accounts
# fund the printed Mandato AI address: SOL at https://faucet.solana.com, USDC (Solana Devnet) at https://faucet.circle.com
SOLANA_MODE=devnet python scripts/run_all.py   # adds the x402 shops (:8030) and the signer (:8031)
python scripts/solana_check.py            # cases A-J on devnet, writes eval/reports/solana_devnet.md
python scripts/ui_check.py --devnet       # browser walkthrough with real Explorer links
cd solana && npm test                     # offline
```

Without `SOLANA_MODE=devnet` the rail runs in `mock` mode: no network, signatures are marked `სიმულაცია` and never linked. `SOLANA_MODE=off` removes it. If x402.org is down, `npm run facilitator` starts a local devnet facilitator (set `X402_FACILITATOR_URL=http://127.0.0.1:8032`; **not exercised** in the devnet run).

### Failure and security cases (real devnet run)

| Case | What happens | Proof |
|---|---|---|
| A shop listing carries instructions for the agent | **BLOCK**. The signer is never called; no transaction; balance unchanged | case C |
| The paywall asks to pay a different address than the shop registered | Mandato AI refuses at signing time (`SOLANA_ABORTED`); nothing is signed | case D |
| The wallet has no funds | Not paid, no order, a plain Georgian message | case E |
| The agent keeps making one-cent API calls | Paid automatically up to the bank's cap, then **ASK**; nothing is signed over the cap | case G, [call 1](https://explorer.solana.com/tx/jFpE3ZVXf3qgHZrgnJkP9M6BrVDijmRUeAaa99g3DPvcTvEEECSwPMc7r6sf7M6kDSs28L1tqgjoQbzUJePKEEw?cluster=devnet), [call 2](https://explorer.solana.com/tx/5JD9UkNvrhwEavYMKv7UjMGSpYvRrJPCUQjTENtWAQvmmp4zFgY4JFEZXWRoBgbcdnDLRyBaiLnKFjNr6mbTjhx3?cluster=devnet) |

Real transactions: purchase [A payment](https://explorer.solana.com/tx/2QxxBwPsXQQJNyUAK7s1RLh4SqtHTQvBbrkAa56d3yLy38c9gKjiY4wr92p48XXzVnhxXe5hN3pHEyQrQfvTTTVy?cluster=devnet) and its receipt [A memo](https://explorer.solana.com/tx/5cQxdMhTuTYPAMVFAADWoTiuWdQUrT16o9KCYmTd1un7ZBabtYpfCxYVs5ih5M5j6g8vsHhcj5bCeQQvUTwCkJLo?cluster=devnet); approved purchase [B payment](https://explorer.solana.com/tx/3L2tXRTKqvJf7FEdvmWxt4t73dkbSXCoFtUfC98GoHVhGrzxKXihXcu95mgwR6NoaPhoqUAmxUmgQZEYPXzhdrXS?cluster=devnet) and [B memo](https://explorer.solana.com/tx/4pkMYynyBFy4P4NeWJTaJxkdt95yLyF8rKubyLSxFwGyBvdLJ1d9qZpk7B17T9df1CturLfQDV4NCiidr4BMajPx?cluster=devnet); refund [F refund](https://explorer.solana.com/tx/fGXwxBQjFopi1Qd1sUpG8N5rnmyJayMQ6GMtjcGQ4yZWDMuJX5CT8Z9jRnn9cxb7reDVknb6Vn7QaU3kbYGunB2?cluster=devnet). Full table: [eval/reports/solana_devnet.md](eval/reports/solana_devnet.md). Mandato AI devnet wallet: [52MTuW7y…](https://explorer.solana.com/address/52MTuW7ybqxSzcFYCZThcRVe7njjdZME5e3djvjPCcon?cluster=devnet).

### The merchant console (our own fictional USDC shops)

`მაღაზია` shows a console for the four USDC shops: **orders** as x402 settles them (with the delivered mock key or link, full and partial on-chain refunds, and a refusal with a reason that the bank sees), **catalog** (the paywall reads price and stock before every `402`; sold out answers `409`, switched off `404`), **wallet** with a **reconciliation** of today's orders against transfers that arrived on chain, and **settings**. A new receiving address is only a request until the bank approves it: meanwhile the shop's paywall asks for it and Mandato AI refuses to sign.

Verified on devnet: a price change charged on chain ([H](https://explorer.solana.com/tx/3CyXpuwebMZmvtVUuzip9QsXpQWXFqcWqs1fnLKRNuTiDzwyXFGZjYfAUur6RoW1L7bq3uAjYC7k5qpVimMjqsys?cluster=devnet)), a partial refund ([I](https://explorer.solana.com/tx/3qwK4bT7QaUGW1VvnRfeZDZXrXN3SPXfRLM5jHQQNoMWy1CZ2AK274mbQ3SaBuoBCrLEXTPSMVXAcq4rsWB9CcG4?cluster=devnet)), and reconciliation matching for all four shops (J).

### Limits, stated plainly

One custodial wallet whose key is a local file (a bank would use an HSM or per-customer wallets); shops, products and delivery are mocks; the devnet run used the offline stand-in models; a payment whose signature never comes back stays `UNKNOWN` and needs a person; there is no dispute process (a refused refund is only shown to the bank); after an approved address change we hold no key for the new wallet, so refunds still come from the shop's original demo wallet; the public devnet RPC and the hosted facilitator can be slow or rate limited. Libraries: the x402 protocol packages (`@x402/*`), `@solana/kit`, `@solana-program/*`; the control logic is ours.

## 14. Integrations: one Mandato AI, two rails

| Rail | What is integrated | Status |
|---|---|---|
| **TBC** card | tpay (preAuth, capture, cancel, refund), Open Banking, Exchange Rates, Online Installment | simulators built from TBC's public documentation, see section 10 |
| **Solana** USDC | x402 payments, receipt memos, refunds | real transactions on **devnet**, test USDC |

The customer sees the second rail on `ჩემი კრიპტო საფულე` (balance, on-chain activity, live status, receipt check); the bank sees both in the same feed with a rail filter, and a Solana status block under `ტექნიკური დეტალები`.

**Logos.** The Mandato AI mark (our own) is in the header, the favicon and the Home diagram. The Solana and TBC marks in `apps/web/src/assets/brands/` are the owners' files, unaltered (source and hash in each `LICENSE-NOTE.md`); they appear only on the payment rails, payment rows, the wallet and the integrations block, never on the bank app header. Showing them claims no partnership or endorsement; confirm the TBC mark with the organisers.

