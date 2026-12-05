# CLAUDE.md — Mandato AI: "3-D Secure for AI agents"

Project context for Claude Code. Read fully before doing anything.

## 0. Hard rules (read first)
- This is for the **GAIA National AI Hackathon 2026** (Georgian AI Association, main partner **TBC Bank**, host University of Georgia), **Dec 5–6 2026, 11:00–20:00 both days**. Task PDF: `../GAIA National AI Hackathon 2026 Task.pdf` (Georgian).
- **Projects created before the hackathon are forbidden.** Until Dec 5 only environment setup and non-code prep (docs, scenario lists, attack lists, designs) are allowed. Do NOT write project logic before Dec 5 unless the user explicitly confirms they accept the disqualification risk. Create the GitHub repo at the event so history starts Dec 5.
- **Only sandbox payments.** No real money, real card data, or production API keys.
- Forbidden: ready-made agentic commerce platforms/toolkits that already solve the task (may be studied for inspiration); simple chatbots with scripted flows — the agent must decide dynamically.
- Required: modern LLMs with tool calling, agentic workflows, **MCP**, at least one agentic commerce standard (**AP2**, UCP, or ACP imitation), sandbox payment (e.g. TBC Sandbox), open libraries/SDKs allowed.
- Team works on macOS. Python venv: `bash scripts/setup_mac.sh`, then `source .venv/bin/activate`. Python ≥3.10. Node for frontends.

## 1. The hackathon task (summary of the PDF)
Theme: **Agentic Payments and AI E-commerce**. AI agents can search, compare and fill carts but stop at payment. Open questions: what the agent is allowed to buy, how to make sure nobody manipulates it, what happens when something goes wrong.

Four challenges: (1) authority control — categories/amount limits, when to stop for human confirmation; (2) security / prompt injection (e.g. hidden instructions in product descriptions); (3) fragmentation — AP2/UCP/ACP are built around Stripe/Visa/Mastercard, Georgian shops use local banks; (4) post-purchase — refunds, disputes, checking quality of the agent's work.

Goal: systems that (1) let an agent complete purchase + payment autonomously, (2) ensure human control and clear authority limits, (3) protect against manipulation and wrong payments.

Tracks: 01 Mandates & Human Control · 02 Agent Security & Red-teaming (Agent Firewall) · 03 Agent-ready Georgian merchant (UCP/MCP endpoint) · 04 Georgian-speaking shopping agent · 05 Post-purchase refunds & disputes.

**Submission:** selection round = 2-minute video + public GitHub repo with README. 10 teams to the final (+2 jury picks). Final = 10 min incl. Q&A, live demo that must show: full process on a real example, payment verification, at least one failure case and how the system handles it. Example demo flow: request → agent decision → sandbox payment → status.

**README must contain:** technologies, AI models and protocols, system design; setup & run instructions; how the AI solves the task; what is real vs test/mock. Optional presentation.

**Judging (3 criteria):** (1) realism of business problem, Georgian context, innovation; (2) system design & technical soundness incl. modern agentic best practices; (3) security & stability. MVP doable in 2 days but not superficial; "chatbot that picks a product and sends a payment link" is not enough.

**Principles:** (01) agent, shop, payment and control logic clearly separated; control component works **independently of the agent**; README has architecture diagram + trade-offs, error scenarios, scaling. (02) clear business problem, target user, Georgian-market fit, differs from alternatives. (03) agent plans dynamically, justifies choices, doesn't get confused in unexpected/error scenarios. (04) mandatory human-in-the-loop at exactly the right moment, manipulation blocked, actions logged in an audit log. (05) standard used and justified (AP2/UCP/ACP imitation); handles not only success but declined payments, callbacks, refunds. (06) demo shows standard + failure scenario; docs clearly separate real vs mock.

## 2. Our idea: Mandato AI
**One line:** an independent trust engine between any AI shopping agent and the bank. The user authorizes once (plain Georgian mandate + one strong confirmation); for each payment the agent proposes, Mandato AI computes an **intent-confidence score** = probability the user would approve this exact payment. High → pay automatically; medium → TBC holds the money (pre-auth) and asks the human with reasons; low → block.

**Pitch:** "Agents stop at payment because a bank can't trust them alone, and asking a human 50 times doesn't work either (approval fatigue). Mandato AI = 3-D Secure for AI agents: authorize once, get asked only when it matters — 3 questions instead of 47, every manipulation caught."

**Key differentiator:** bank fraud scores ask "is this the cardholder?"; Mandato AI asks "**is this what the user meant?**" Mastercard/Google Verifiable Intent proves *what was authorized*; Skyfire etc. enforce *limits*; nobody judges intent alignment *inside* the authorization ("authorized, counterparty approved, only the intent is wrong").

**Problems it solves (from our problem map):** P1 payment authentication assumes a human (SCA); P2 people can't express intent as rules; P3 approval fatigue / when to ask; plus P5 manipulation, P8 Georgia cut off from global protocols, P9/P10 disputes and "did it do what I meant".

**Why it fits:** covers all tracks (01, 02 deep; 03, 04 thin; 05 via refunds + intent receipt), all hard requirements, speaks TBC's language (3-D Secure frictionless vs challenge flow), and produces measured results.

## 3. User story
1. User writes in Georgian: "Buy a birthday gift for my sister, something tech, up to 150 GEL, before Dec 12, only trusted shops."
2. **Mandate compiler** (LLM) → formal AP2-style mandate + **test cases preview** (examples of carts → AUTO/ASK/BLOCK) so the user catches misunderstandings before signing.
3. One strong confirmation in a **mock TBC app**.
4. Shopping agent searches 3 mock Georgian shops via MCP, proposes a cart.
5. Mandato AI scores independently → AUTO (pre-auth + capture) / ASK (pre-auth held + push with reason codes) / BLOCK.
6. Everything recorded in a hash-chained **intent receipt** (mandate, alternatives, score, reasons, approvals) used for refunds/disputes.

## 4. Architecture
```
user-app (React) ──┐
tbc-mock-app     ──┤
dashboard        ──┤──► mandato-core (FastAPI)
                   │      ├─ /mandates  compiler + test cases
shopping-agent ────┘      ├─ MCP tool: request_payment   (the ONLY way to pay)
  (NO payment tool)       ├─ score engine + auditor + firewall
  │ MCP                   ├─ approvals (attention budget)
  ▼                       ├─ receipts (hash chain, SQLite)
shops-mcp (3 shops,       └─ payment-adapter
 1 malicious)                  ├─ tbc_openbanking (real sandbox if granted)
                               └─ tbc_card_sim (MOCK, mirrors tpay)
```
Design rule: the shopping agent has **no payment tool**. A fully hijacked agent can only propose.

## 5. Scoring (v1, calibrated at the event)
1. **Hard limits** (deterministic, never overridden; any fail → BLOCK): budget, amount range, allowed shop, category, deadline, cart hash unchanged.
2. **Signals** (base 0.50, clamp [0,1]): intent_match (auditor, structured fields only, −0.30..+0.25); auditor_agrees (−0.20/+0.10); price_sanity vs other shops (−0.25..+0.05); merchant_trust (−0.20..+0.05); novelty (−0.10..0); contamination = agent read untrusted text before deciding (−0.20/0); margin near limit (−0.05/0). **Never** use the agent's self-reported confidence (LLMs are overconfident).
3. **Stakes thresholds** (amount × irreversibility): low (≤50 GEL, cancellable) AUTO≥0.70, ASK 0.40–0.70; medium (≤300) AUTO≥0.80, ASK 0.50–0.80; high (>300 or final) AUTO≥0.92, ASK 0.60–0.92; below → BLOCK.
4. **Attention budget**: user sets max asks/week; when used up, low-stakes ASK → BLOCK + weekly summary.
5. **Reason codes** shown to the user only. The agent receives only AUTO/ASK/BLOCK (prevents gaming); rate-limit cart proposals; repeated near-misses lower trust.
6. **Calibration**: ~200 labelled synthetic scenarios (`eval/scenarios.csv`, 2 labellers each) → tune weights → reliability chart. Be honest: heuristic v1, learned v2.
7. Learning guardrail: learn from rejections, ignore approvals faster than ~2s, never auto-raise limits.
8. Cold start: first 3 purchases always ASK.

## 6. Auditor + firewall
- Auditor = second, smaller LLM; never sees merchant free text; compares item's structured fields with the user's original words; independently re-derives the choice (CaMeL / dual-LLM pattern).
- Firewall sanitizes shop-sourced text, flags instruction-like content (Georgian, translit, mixed), fake urgency, fake "TBC verified".
- Contamination tracking: did the agent's decision path read untrusted text.

## 7. Standards: AP2 mapping
- AP2 current terms: **Checkout Mandate** (to merchant) and **Payment Mandate** (to credential provider / network / processor), each **open** (constraints) and **closed** (exact authorized transaction).
- Open Payment Mandate constraints map to our hard limits: `payment.budget`, `payment.amount_range`, `payment.allowed_payees`, `payment.allowed_payment_instruments`, `payment.agent_recurrence`.
- Closed Payment Mandate has optional **`risk_data`** ("map of relevant risk signals", contents undefined) → **Mandato AI score + reason codes go there**. Pitch: Mandato AI is a `risk_data` profile for AP2, not a new protocol.
- Spec: https://ap2-protocol.org/ (payment_mandate, checkout_mandate pages).

## 8. Payments (TBC)
- **TBC E-Commerce (tpay)**: `POST /v1/tpay/payments` with `preAuth: true` blocks amount; complete via `/v1/tpay/payments/:id/completion` (within 30 days); `/cancel`; `callbackUrl` gets POST with PaymentId only — **no signature, only IP allowlist** → never trust callback body, always GET payment status. ⚠ Public docs describe testing **on production** (100 GEL test limit, 0.10 GEL product) → violates no-real-money rule. So we build `tbc_card_sim` that mirrors this API, clearly labelled MOCK.
- **TBC Open Banking sandbox**: `https://test-openbanking.tbcbank.ge` (NextGenPSD2-based Georgian standard v0.8): payment initiation, authorisations, v2 recurring-payments with per-payment initiations → fits "authorize once" (consent = strong auth, then initiations). No hold for A2A, so ASK on this rail = don't initiate until approved. Production needs QWAC cert.
- Adapter: one interface, two backends. Waiting on organizers: which sandbox they provide (email in `docs/questions_for_organizers.md`).
- Flows: AUTO = create(preAuth) → completion → callback → GET; ASK = create(preAuth) → push → approve→completion / reject→cancel; BLOCK = nothing created; DECLINED → agent offers another instrument/installments; merchant fails → cancel hold; refund after completion.

## 9. Integration story (pitch; only Layer 1 is built)
1. **MCP payment gateway** (built): any agent (ours, Claude/ChatGPT/Gemini connectors) pays only via Mandato AI's `request_payment`.
2. **Inside AP2**: score in `risk_data`.
3. **At the bank (issuer)**: TBC runs Mandato AI next to its fraud engine; ASK = push in TBC app. "TBC Agent Secure."
4. **Next to card networks**: complements Mastercard Verifiable Intent.
Liability proposal: AUTO wrong → operator refunds (like 3DS liability shift); ASK approved → user; merchant broke cart → merchant.

## 10. Screens
1. **User app**: Georgian chat, mandate preview with test cases (AUTO/ASK/BLOCK examples), "Confirm with TBC".
2. **Mock TBC app**: confirm mandate; ASK push with amount, shop, confidence %, reasons, "money held, not paid", Approve/Reject.
3. **Dashboard** (projector star): score gauge, reasons, live feed, threshold slider, counter "Naive 47 questions → Mandato AI 3; manipulations caught 2/2; wrong auto-payments 0", calibration chart, intent receipt viewer.
4. **Mock shop admin**: edit a product description — a judge can type their own attack live.

## 11. Demo script (final, ~6 min of 10)
Problem (30s) → Georgian mandate + test cases + TBC confirm (60s) → AUTO purchase paid (60s) → attack in malicious shop description: agent fooled, auditor disagrees, score 0.21 BLOCK with reasons (60s) → ASK: new shop +18% price, money held, reject → cancel → agent re-plans (45s) → failures: card declined, shop fails → cancel (30s) → results slide 47→3 + attack table + calibration (45s) → business/integration (30s).

**2-min video:** problem → mandate → AUTO → attack blocked → ASK approve in TBC app → "47 → 3. Mandato AI: 3-D Secure for AI agents."

## 12. Repo layout (already scaffolded)
```
mandato-ai/
├── CLAUDE.md, README.md (12 required sections), requirements.txt, .env.example, .gitignore
├── docs/  interfaces.md (JSON formats, score, flows) · plan.md · questions_for_organizers.md
├── core/       mandates, compiler, score, auditor, firewall, approvals, receipts, MCP gateway
├── payments/   tbc_openbanking.py, tbc_card_sim.py
├── agent/      shopping agent (LLM + MCP client, no payment tool, re-plans after BLOCK)
├── shops/      3 MCP shop servers + catalogs/ (1 malicious)
├── apps/       user-app, tbc-mock-app, dashboard (Vite + React, scaffold at event)
├── eval/       scenarios.csv, attacks_ge.csv, benchmark.py, calibration.py
└── scripts/setup_mac.sh
```
Stack: Python + FastAPI, MCP Python SDK, Anthropic/OpenAI SDK (strong model for agent, smaller for auditor), SQLite, cryptography (signatures, hash chain), pandas/matplotlib (calibration), React/Vite frontends, pytest.

## 12b. Build status (2026-12-01)
The user chose to build before the event, accepting the disqualification risk (see §0). The MVP is implemented: see README.md, docs/BUILD_PLAN.md and docs/demo_script.md. Do not backdate files or history. Run `pytest` and `python scripts/ui_check.py` after changes. Measured numbers live in eval/reports/ and replace the illustrative ones in §2 and §11.

## 13. Team roles (default 4)
A agent + shops + firewall + attack tests · B score engine + auditor + calibration + benchmark · C core API + payments + TBC + receipts · D frontends + README + video + pitch. (3 people: merge A+B. 5: add QA/presentation.)

## 14. Timeline
**Before event (no code):** send organizer email; everyone runs setup + reads AP2/MCP/TBC docs; fill eval/scenarios.csv (~200) and eval/attacks_ge.csv (~30); design 3 catalogs (~40 products each); architecture diagram, mockups, demo script, pitch.
**Day 1:** 11:00 repo + interfaces · 11:30–13:30 shops / hard limits / core+SQLite+receipts / chat UI · 14:00–16:30 agent / signals / card sim + TBC sandbox / TBC mock app · **16:30 Milestone 1: end-to-end AUTO** · 17:00–19:00 malicious shop + re-plan / mandate compiler + test cases / decline-cancel-refund / dashboard · **19:00 Milestone 2: AUTO/ASK/BLOCK**.
**Day 2:** 11:00–13:30 firewall + contamination / auditor + reasons / attention budget / dashboard reasons + slider · 14:00–15:30 attack run / calibration / benchmark 20 tasks naive vs Mandato AI / counter + chart · **15:30 feature freeze** · README, video · 17:30 rehearse 3×, backup video · 19:00 push + submit (confirm deadline).
Rules: always keep `main` working; cut scope if Milestone 1 slips; label every mock.

## 15. Known risks + answers
- TBC sandbox unclear → simulator fallback, labelled.
- Looks abstract → invest in dashboard and live attack.
- Scope → only Layer 1 + one real rail + simulator.
- "Just if-else?" → deterministic gates by design + calibration + measured results.
- "Same as Verifiable Intent?" → VI proves authorization; Mandato AI judges match within it.
- Auditor fooled? → never sees free text; hard limits deterministic.
- Privacy → run inside bank, hashes in receipts, selective disclosure.
- Latency → small auditor model, skip for very low stakes.
