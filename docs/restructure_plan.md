# Mandato AI (formerly Ndoba): rebrand + restructure plan

> Read this whole file before changing anything. It is the spec for one restructuring pass.
> Goal: the product must read, from the first screen, as **infrastructure that sits between the customer and the bank**,
> configured by three parties (bank, customer, merchants) and used by AI agents, not as yet another shopping agent.
> Rule from the owner: **nothing extra, nothing missing**. Reorganize ownership, flow and UI; do not invent new features
> beyond what this file lists. Keep all working logic, all TBC mocks exactly as they are, Georgian UI text everywhere.

---

## R. Rebrand: Ndoba → **Mandato AI** (do this first, as step 0 of §7)

### R1. Name
- Product name: **Mandato AI** (always Latin script, also inside Georgian text). Short form in tight UI: **Mandato**.
  Georgian grammar: `Mandato AI-ის`, `Mandato AI-მ`, `Mandato AI-ს`.
  Why the name: the product is built around the AP2 **mandate**; it is the guardian of what the human mandated.
- Tagline stays: `3-D Secure AI აგენტებისთვის`.
- **Careful:** the Georgian word `ნდობა` also means "trust" as a normal word. Replace it **only where it is the product
  name** (logo, title, "ნდობამ გადაწყვიტა", stamps, help texts that name the product). Keep it where it means trust,
  e.g. `ნდობის შეფასება` (merchant trust rating). Check every hit of `ნდობ` in `apps/web/src` by hand.
- Code / identifiers (rename everywhere, in one commit, tests updated):
  - `ndoba` → `mandato` in identifiers: `ndoba_key*`/`ndoba_jwk` → `mandato_key*`/`mandato_jwk`, `ndoba-auth`,
    `ndoba-token`, `ndoba-open`, `ndoba-core`, `ndoba-web` (package.json name), `ndoba_questions`, `ndoba_only`, etc.
  - MCP gateway server name `ndoba-gateway` → `mandato-gateway`; tool prefix seen by agents `ndoba__request_payment`
    → `mandato__request_payment` (same for `get_mandate`, `approve_payment` references in tests/docs).
  - Receipt / risk_data schema ids: `ndoba.intent-confidence.v1` → `mandato.intent-confidence.v1`; other `ndoba.*` ids likewise.
  - Env: `NDOBA_DATA_DIR` → `MANDATO_DATA_DIR`, but **still read `NDOBA_DATA_DIR` as a fallback** so the owner's existing
    `.env` keeps working; update `.env.example`. DB file `ndoba.db` → `mandato.db` (demo reset recreates it).
  - Demo hostnames `*.ndoba.test` → `*.mandato.test`.
  - `README.md`, `CLAUDE.md`, all `docs/*`, `eval/reports/*` (regenerate if a script writes them), `apps/web/index.html` `<title>`.
  - Do **not** rename the folder on disk (`ndoba/`) or the venv; the public GitHub repo will be called `mandato-ai`.
- After the rename, `grep -rIi "ndoba" --exclude-dir=.venv --exclude-dir=node_modules --exclude-dir=data .` must only
  return the env fallback line and this plan file.

### R2. Visual design system (look & palette taken from hinkal.io, measured from its live CSS)
> This replaces the earlier merme.ai (wine-red) palette. If any `#96334f` / `#b87487` / `#0f0c0d` / Noto Serif Georgian
> styling was already applied, replace it with this one.

**Feel:** deep midnight-navy, calm "fintech / privacy" look. Soft lavender accent, frosted glass-like cards with thin light
borders, a faint dotted grid on the page background, a warm cream→gold gradient only on the big Home headline. Generous
spacing, large rounded corners, pill-shaped primary buttons with **dark text on lavender**.

Dark "night" theme is the **default** (hinkal.io is dark). A light "day" theme exists via `data-theme="day"` on `<html>`,
switched by a small ☾/☀ button in the top bar (remember the choice in localStorage inside try/catch). The day values are
derived to match (hinkal.io has no light mode). Remove the old purple palette (`#6a4ce2`, `#8b6cf6`, `#8e74f2`, ...) and
all gradients on buttons.

Map these onto the existing variables in `apps/web/src/styles.css` (keep the variable names the app already uses, add the new ones):

| token | night (default) | day | used for |
|---|---|---|---|
| `--page` | `#090922` | `#f3f4fa` | page canvas |
| `--page-deep` | `#03031a` | `#e8eaf5` | top bar, footer, phone-frame bezel |
| `--surface` | `#181831` | `#ffffff` | cards, inputs |
| `--glass` | `rgba(198,207,255,0.06)` | `rgba(9,9,34,0.03)` | translucent cards on the page background |
| `--soft` | `#131329` | `#eceef8` | nested panels, tab track |
| `--pop` | `rgba(26,25,52,0.92)` + `backdrop-filter: blur(12px)` | `rgba(255,255,255,0.92)` + same blur | menus, popovers, sticky top bar |
| `--ink` | `#dee1f1` | `#090922` | headings, primary text |
| `--ink-2` | `#abaebe` | `#5f6272` | secondary text |
| `--ink-3` | `#787b8b` | `#787b8b` | hints, meta |
| `--ink-cool` | `#acb4de` | `#4a4f78` | labels, small captions |
| `--line` | `rgba(198,207,255,0.08)` | `rgba(9,9,34,0.08)` | borders |
| `--line-strong` | `rgba(222,225,241,0.20)` | `rgba(9,9,34,0.16)` | stronger borders, secondary button border |
| `--axis` | `#5f6272` | `#9194a4` | hover borders, chart axes |
| `--hover` | `rgba(222,225,241,0.07)` | `rgba(9,9,34,0.05)` | row / button hover bg |
| `--brand` | `#b8b8ff` | `#5b5bd6` | primary buttons, active tab bg, focus |
| `--brand-hover` | `#cbcbff` | `#4a4ac4` | primary hover |
| `--brand-strong` | `#9595ff` | `#4a4ac4` | progress bars, selected states, chart series 1 |
| `--brand-deep` | `#8383f0` | `#3d3db0` | gradient end on highlight cards |
| `--on-brand` | `#090922` | `#ffffff` | text on primary buttons (dark text on lavender at night) |
| `--brand-ink` | `#b8b8ff` | `#4a4ac4` | links, active text, accent text |
| `--brand-soft` | `rgba(184,184,255,0.12)` | `rgba(91,91,214,0.10)` | selected rows, soft badges |
| `--brand-ring` | `rgba(184,184,255,0.45)` | `rgba(91,91,214,0.45)` | focus ring |
| `--cream` | `#f2dcb3` | `#9a7a3c` | Home headline gradient start, highlights |
| `--gold` | `#ccac71` | `#7a5a20` | headline gradient end |
| `--good` | `#7ad9a8` | `#1f7a4d` | AUTO, success, chain verified |
| `--warning` | `#e8c27a` | `#8a5a10` | ASK, holds, "simulation" notes |
| `--critical` | `#ff8f9c` | `#b3263a` | BLOCK, declines, errors |
| `--good-soft` / `--warning-soft` / `--critical-soft` | same colour at 12% alpha | same colour at 10% alpha | outcome backgrounds |
| `--shadow` | `0 1px 0 rgba(255,255,255,0.05) inset, 0 24px 60px -30px rgba(0,0,0,0.8)` | `0 1px 2px rgba(9,9,34,0.06), 0 18px 40px -26px rgba(9,9,34,0.25)` | cards |

- **Page background:** `var(--page)` with a faint dotted grid:
  `background-image: radial-gradient(rgba(198,207,255,0.07) 1px, transparent 1px); background-size: 24px 24px;`
  (day: `rgba(9,9,34,0.06)`), plus a soft lavender glow at the top:
  `radial-gradient(ellipse 60% 40% at 50% 0%, rgba(149,149,255,0.12), transparent 70%)`.
- **Cards:** `background: var(--surface)` (or `var(--glass)` for cards sitting directly on the page), `border: 1px solid var(--line)`,
  `border-radius: 20px`, `box-shadow: var(--shadow)`. Nested panels 14px radius, inputs and small buttons 12px.
- **Highlight card** (the decision card's header band and the Home "how it works" hero card): lavender gradient
  `linear-gradient(135deg, #cbcbff 0%, #9595ff 100%)` with `--on-brand` dark text, like hinkal's balance card.
  Use it sparingly: at most one per screen.
- **Primary button:** `background: var(--brand); color: var(--on-brand); font-weight: 500; border-radius: 999px (pill);
  padding: 10px 20px; border: 0`; hover `var(--brand-hover)`. **Secondary:** transparent, `1px solid var(--line-strong)`,
  text `--ink`, radius 12px. **Quiet:** text-only `--ink-2`.
- **Top bar:** sticky, `var(--pop)` with blur, bottom border `var(--line)`; role pills: active = `--brand` bg + `--on-brand`
  text, inactive = `--ink-2` text on transparent, radius 999px.
- **Home headline:** `background: linear-gradient(90deg, var(--cream), var(--gold)); -webkit-background-clip: text; color: transparent;`
  The rest of the page uses plain `--ink`.
- **Outcome colours** everywhere (cards, chips, charts, bell): **AUTO = `--good`, ASK = `--warning`, BLOCK = `--critical`**,
  each with its soft background. Layer chips (§1 provenance) use `--glass` bg + `--ink-cool` text; the decisive one uses
  `--brand-soft` + `--brand-ink`.
- **Charts:** series 1 `--brand-strong`, series 2 `--cream`, positive `--good`, negative `--critical`, axes `--axis`.
- **Fonts** (self-host so the demo works offline):
  - Headings: **Bricolage Grotesque** 500–700 (`@fontsource/bricolage-grotesque`) for Latin, with
    **Noto Sans Georgian** 600 as the Georgian fallback in the same stack (Bricolage has no Georgian glyphs).
  - Body: **Noto Sans Georgian** 400/500 for Georgian with **General Sans** for Latin (free from Fontshare; put the
    woff2 files in `apps/web/src/assets/fonts/` with its licence). If General Sans cannot be fetched, use
    **Instrument Sans** (`@fontsource/instrument-sans`) instead.
  - Hashes, ids, code: **JetBrains Mono** (`@fontsource/jetbrains-mono`). Base size 15px, line-height 1.55.
- **Logo:** a simple original mark: an "M" monogram in a 10px-rounded square filled with the lavender gradient
  (`#cbcbff → #9595ff`) and a `#090922` letter, next to the wordmark `Mandato AI` (Bricolage Grotesque 600, `--ink`) and
  the small tagline in `--ink-3`. Do not copy Hinkal's logo, icons, illustrations or name anywhere; only the palette and
  general style. Update the favicon (`apps/web/index.html`) to the same mark (inline SVG).
- **Icons:** thin line icons (1.5px stroke) in `--ink-2`; no emoji in navigation (replace 🛍️📦🛡️ in the top bar with line icons).
- The simulated **bank app** (phone frame) keeps its own neutral bank header so it reads as another party's app;
  the phone bezel uses `--page-deep`. Everything else uses the Mandato palette.
- **Contrast:** body text and buttons must meet WCAG AA in both themes; ui_check takes screenshots in **both** themes.

## 0. Context (why we are doing this)

### The hackathon
- GAIA National AI Hackathon 2026, 5–6 Dec, University of Georgia. Theme: **Agentic Payments and AI E-commerce**.
- Must show: LLM tool calling, MCP, AP2/UCP/ACP concepts, sandbox payments only, **human in the loop**, **audit log**,
  declined payments / callbacks / refunds, and a demo with a failure case. Submission: 2-minute video + public GitHub repo.
- Main partner: TBC. Our TBC integrations (tpay card rail, Exchange Rates, Online Installments, Open Banking) are
  **simulators that exactly mirror the real TBC API contracts** (see `docs/tbc_api_mocks.md`). Do not change them.

### What Mandato AI is
"3-D Secure for AI agents." When an AI agent wants to pay, Mandato AI (an independent engine, not the agent) checks whether
this payment really matches what the human meant, and returns **AUTO** (pay), **ASK** (pre-auth hold + question to the
human) or **BLOCK**. It has hard limits, a firewall against prompt injection in listings, an auditor (does the cart match
the intent), a configurable score (weights + thresholds), an attention budget, AP2-style `risk_data` for the bank,
signed + hash-chained receipts, and post-purchase refunds/disputes.

### What is already good (keep)
- Engine logic: `core/engine.py`, `core/evaluate.py`, `core/score.py`, `core/hard_limits.py`, `core/firewall.py`,
  `core/auditor.py`, `core/policy.py`, `core/receipts.py`, `core/postpurchase.py`.
- MCP gateway `core/gateway.py`: the agent's only door to money (`get_mandate`, `request_payment`). The demo agent
  (`agent/`) has no payment tool and goes through this gateway.
- TBC simulators in `payments/`. Shops as MCP servers in `shops/`.
- 432 tests pass; `scripts/ui_check.py` passes on desktop and phone.

### What is wrong today (the reason for this pass)
1. **The app opens on "🛍️ ყიდვა".** Main tabs are ყიდვა / შეკვეთები / ლიმიტები; bank app, bank operator and shop
   cabinet are hidden in a "კაბინეტები" dropdown (`apps/web/src/App.tsx`, `MAIN` / `OTHER`). A judge sees a shopping
   app, not a trust layer.
2. **Bank configuration lives in the user's space.** Policy endpoints are `@user` routes in `core/api.py`
   (`/policy`, `/policy/try`, `/policy/simulate`, `PUT /policy`, `/policy/reset`, `/dashboard`, disputes resolve).
   The "ბანკის ოპერატორი" dashboard and `PolicyEditor` render under `LoginGate role="user"` and call `api("user")`.
3. **Merchant trust has no clear owner.** Base tier is hard-coded in `common/shop_directory.py`; only `record.*`
   is learned. The customer's "ლიმიტები და ნდობა" page also has "მაღაზიების ნდობა". Nobody can see a merchant's
   score or why it is what it is.
4. **"მაღაზიის კაბინეტი" is not a merchant view.** `screens/Shop.tsx` is a demo attack tool (injects text into
   listings, changes prices) using the user session. A real merchant would see its reputation and integration.
5. **The agent looks like it *is* Mandato AI.** The agent chat is our main screen; the fact that any MCP agent can connect
   through the gateway is invisible.
6. **Decisions don't say which layer decided.** The customer cannot tell if a BLOCK came from the bank's rule, their own
   limit, the merchant's reputation, the firewall or the intent check.
7. **"Bank" means two things.** `Bank.tsx` is the *customer's mobile banking app* (approvals with PIN, mandate signing,
   installments, cards). "ბანკის ოპერატორი" is the *bank's risk team*. They must be separated by name and role.

---

## 1. Target product model

### Parties and what each one owns

| Party | Who it is | Owns / does | Cannot do |
|---|---|---|---|
| **ბანკი (რისკ-გუნდი)** | bank operator | weights, AUTO/ASK thresholds, custom rules, **bounds** (max limits customers may set), merchant overrides (block / force tier), disputes resolution, audit view | approve a specific customer purchase |
| **მომხმარებელი** | the human | own limits *inside bank bounds*, "always ask me" rules, personal allow/block list of shops, brand/category exclusions, address; talks to their agent; approves ASK in the bank app with PIN; kill switch | loosen anything beyond bank bounds; change a merchant's tier |
| **ბანკის აპი** | the customer's phone app (part of the customer role) | signs mandates, approves/rejects ASK, installments, cards & balances | – |
| **მაღაზია** | merchant | connects (UCP/MCP endpoint, signing key, IBAN), sees its own reputation score and reasons | set its own score or tier |
| **AI აგენტი** | any MCP-capable agent | reads mandate, searches shops, proposes via `request_payment` | pay, approve, capture, refund, see the score formula |
| **Mandato AI** | us | evaluates every payment, computes merchant reputation, writes receipts, talks to TBC rails | – |
| **TBC** | rails (simulated, exact contracts) | preAuth / completion / cancel / callback, rates, installments | – |

### Layering rule: **the strictest wins**
- Bank bounds ⊇ customer limits ⊇ mandate. A customer limit above a bank bound is rejected (not silently clamped):
  message `ბანკის ზღვარი: მაქსიმუმ {X} ₾`.
- A bank merchant override (`block`) beats everything. A customer's personal block beats a merchant's good score.
  A customer's personal "allow" cannot unblock a bank-blocked shop.
- Hard limits and safety gates (`score.py` gates) stay in code and are not configurable by anyone.

### Merchant reputation (owned by Mandato AI)
- `score` 0–100 and derived `tier` (`trusted ≥ 80`, `standard 50–79`, `low < 50`; new merchant starts as `standard`
  with label `ახალი`). Start from the directory tier as a prior, then adjust from signals **we already track**:
  delivery record (`record.bad_delivery` / `reliable`), refunds, disputes (lost/won), listings flagged by the firewall
  (injection / pressure), price anomalies (`price.far_above`, `too_cheap`). Each adjustment is a reason in Georgian.
- `score.py` uses the **derived tier** (with bank override applied) instead of the static directory tier.
  `trust.new_to_user` stays per customer.

### Decision provenance
Every reason produced anywhere in the pipeline carries a `layer`:

| layer | Georgian chip | produced in |
|---|---|---|
| `bank_policy` | ბანკის წესი | policy weights/thresholds/custom rules, bank merchant override |
| `user_limit` | თქვენი ლიმიტი | hard limits from mandate/profile, "always ask", personal block |
| `merchant_reputation` | მაღაზიის რეპუტაცია | trust / record / quality reasons |
| `firewall` | ფილტრი | injection / pressure / contamination |
| `intent` | განზრახვა | intent / agreement / auditor / price fairness / novelty / habit |

A proposal also gets `decided_by`: the layer of the decisive reason (the hard limit or gate that forced the outcome, or
`bank_policy` when the outcome came from the score vs. the bank threshold). Receipts store the layer per reason.

---

## 2. The canonical flow (what the site must make obvious)

**Phase 0: setup (once)**
1. Bank sets policy + bounds + merchant overrides → `ბანკი › პოლიტიკა`.
2. Merchant connects → `მაღაზია › კავშირი`; reputation starts → `მაღაზია › რეპუტაცია`.
3. Customer sets limits inside bounds → `მომხმარებელი › ჩემი ლიმიტები`; connects an agent → `აგენტი › კავშირი`.

**Phase 1: task**
4. Customer tells their agent what to buy → `მომხმარებელი › ჩემი აგენტი`.
5. Mandato AI compiles a mandate; customer signs it in the bank app with PIN → `მომხმარებელი › ბანკის აპი`.

**Phase 2: shopping**
6. Agent searches merchants over MCP; Mandato AI's firewall checks what it read (trace visible in `აგენტი › ლოგი`).

**Phase 3: decision** (`request_payment`)
7. Order: hard limits (bank bounds + customer) → firewall → merchant reputation → intent/auditor → score with bank
   weights vs. bank thresholds → **AUTO / ASK / BLOCK**, each reason with its layer.

**Phase 4: money**
8. AUTO: TBC preAuth + completion. ASK: preAuth hold, push to bank app, PIN approve → completion / reject → cancel.
   BLOCK: nothing touches the card. Declined card → other card first, installment second (never automatic).
   `risk_data` goes to the bank with every request.

**Phase 5: after**
9. Delivery / refund / dispute → `მომხმარებელი › შეკვეთები`; disputes resolved in `ბანკი › დავები`;
   outcomes feed back into merchant reputation and customer habit. Everything is in `ბანკი › აუდიტი`.

---

## 3. Backend changes

### 3.1 Roles and auth (`core/auth.py`, `core/api.py`, `.env.example`)
- Keep `user` (customer session) and `bank` (customer's bank-app PIN step-up) as they are.
- Add role **`operator`** (bank risk team) and role **`merchant`** with demo passcodes in `.env.example`
  (`OPERATOR_PASSCODE`, `MERCHANT_PASSCODE`), same lockout logic. Login gate shows the demo code hint like today.
- New routers: `operator = APIRouter(prefix="/api/operator", dependencies=[auth.require("operator")])`,
  `merchant = APIRouter(prefix="/api/merchant", ...)`.

### 3.2 Move bank-owned endpoints to `/api/operator`
- `GET/PUT /policy`, `POST /policy/try`, `POST /policy/simulate`, `POST /policy/reset`
- `GET /dashboard`, `GET /settings/replay` (if operator-facing), `GET /disputes`, `POST /disputes/{id}/resolve`
- audit/receipt-chain view used by the dashboard
- Customer keeps: `/api/user/receipts` (own receipts), `/api/user/disputes` (own disputes, opening one).
- Policy changes stay PIN/passcode-protected and written to the receipt chain, now as the operator.
- Remove the old `@user` versions (no aliases); update the frontend and tests.

### 3.3 Bank bounds (`core/policy.py`, `core/profile.py`)
- Add to the policy model: `bounds = {max_per_purchase, max_monthly, max_auto_amount, installments_allowed}`
  and `merchant_overrides: {shop_id: "block" | "trusted" | "standard" | "low"}`.
- `PUT /api/user/profile` validates against bounds; on violation return 422 with the Georgian message above.
- `GET /api/user/bounds` returns the bounds so the limits screen can show `ბანკის მაქსიმუმი: X ₾` next to each input.
- Hard limits apply both bank bounds and customer limits; the reason says which one fired (`bank_policy` vs `user_limit`).

### 3.4 Merchant reputation (`core/merchants.py`, `core/score.py`, `core/postpurchase.py`)
- `MerchantReputation.compute(shop_id) -> {score, tier, base_tier, override, reasons:[{code, text_ka, delta}], signals}`
  from existing data (orders, deliveries, refunds, disputes, firewall flags, price checks). No new data sources.
- `score.py` reads the effective tier (override > computed). Keep weight names; reasons get `layer="merchant_reputation"`.
- Endpoints: `GET /api/operator/merchants` (list with score/tier/override), `PUT /api/operator/merchants/{id}/override`,
  `GET /api/merchant/{id}/reputation`, `GET /api/merchant/{id}/connection` (endpoint URL, signing-key fingerprint,
  masked IBAN, protocols: UCP/MCP).
- Customer profile: the "მაღაზიების ნდობა" setting becomes a personal list `shops_allow` / `shops_block`
  (keep existing only/except mandate behaviour); remove any customer control over tiers.

### 3.5 Provenance (`core/score.py`, `hard_limits.py`, `firewall.py`, `auditor.py`, `evaluate.py`, `explain.py`, `receipts.py`)
- Add `layer` to every reason object; add `decided_by` to the proposal and receipt. Map per the table in §1.
- `explain.py` Georgian texts unchanged; just carry the layer.

### 3.6 Agent connection (`core/gateway.py`, `core/api.py`)
- `GET /api/agent/connection` (customer session): MCP gateway URL, tool list with one-line Georgian description,
  and the explicit "what the agent cannot do" list (no pay/approve/capture/refund/score). Read from the gateway, don't hardcode tools.
- Agent trace stays where it is (used by `Trace.tsx`).

### 3.7 Demo attack tool
- `/api/demo/shops/*` stays, but is presented in `სცენარები` (Lab), not as the merchant cabinet.
  Allow it with any session (demo only), as today.

---

## 4. Frontend: new information architecture (`apps/web/src`)

### 4.1 Top bar (`App.tsx`)
```
[M Mandato AI · 3-D Secure AI აგენტებისთვის]  [როგორ მუშაობს] [მომხმარებელი] [ბანკი] [მაღაზია] [აგენტი]   🔔  Gemini ✓
```
- Five top-level entries. Home first. No more "კაბინეტები" dropdown.
- One brand accent for everything (see §R2); roles are told apart by label + Tabler-style line icon, not by colour.
  The active role pill uses `--brand` background with white text; inactive pills are `--ink-2` text on transparent.
- Under the bar, each role shows a sub-tab row. On phone: role pills become a compact select; sub-tabs scroll horizontally.
- Each role has its own `LoginGate` (`user`, `operator`, `merchant`; agent uses the customer session).
  The bank app keeps its PIN step-up inside the customer role.

### 4.2 Routes
| Route | Screen | Built from |
|---|---|---|
| `#/` | **როგორ მუშაობს** (landing) | new `Home.tsx` |
| `#/customer/agent` | ჩემი აგენტი (chat + Mandato AI decision cards) | `User.tsx` |
| `#/customer/bank-app` | ბანკის აპი (phone frame: approvals, mandates, installments, cards) | `Bank.tsx` |
| `#/customer/orders` | შეკვეთები (delivery, refund, dispute) | `Orders.tsx` |
| `#/customer/limits` | ჩემი ლიმიტები (inside bank bounds) | `Limits.tsx` |
| `#/bank/overview` | მიმოხილვა (metrics) | `Dashboard.tsx` overview |
| `#/bank/policy` | პოლიტიკა (weights, thresholds, rules, bounds, simulation) | `PolicyEditor.tsx` + bounds |
| `#/bank/merchants` | მაღაზიები (reputation table + override) | new small table |
| `#/bank/disputes` | დავები | existing dispute UI from dashboard |
| `#/bank/audit` | აუდიტი (receipt chain + verify) | existing audit section from dashboard |
| `#/merchant/reputation` | ჩემი რეპუტაცია (shop picker for demo) | new small screen |
| `#/merchant/connection` | კავშირი (UCP/MCP endpoint, key fingerprint, IBAN) | new small screen |
| `#/agent/connection` | კავშირი (gateway URL, tools, can/cannot) | new small screen |
| `#/agent/log` | ლოგი (tool calls trace) | `Trace.tsx` |
| `#/lab` | სცენარები (scenario runner + attack injection tool) | `Lab.tsx` + `Shop.tsx` |

Old hashes (`#/user`, `#/orders`, `#/limits`, `#/bank`, `#/dashboard`, `#/shop`) redirect to the new ones so nothing breaks.

### 4.3 Home (`#/`): the first thing a judge sees
1. One line: `Mandato AI დგას AI აგენტსა და ბანკს შორის: ყოველ გადახდაზე წყვეტს, გადაიხადოს, გკითხოთ თუ დაბლოკოს.`
2. The diagram (SVG, clickable nodes → role routes): ბანკი on top (წონები, ზღვრები, წესები); მომხმარებელი left
   (ლიმიტები, დასტური); მაღაზიები right (რეპუტაცია); Mandato AI centre (AUTO / ASK / BLOCK); AI აგენტი bottom-left
   (MCP-ით, ფულის გარეშე) with an arrow into Mandato AI; TBC გადახდა bottom (preAuth / capture / refund).
3. Three short cards under it: "ვინ რას აკონტროლებს" (bank sets the frame, customer tightens inside, Mandato AI scores shops,
   agent only asks), "უმკაცრესი იმარჯვებს", "ყველაფერი ქვითარშია".
4. Demo buttons that run a scenario and jump to the right screen: `ჩვეულებრივი ყიდვა → AUTO`, `საეჭვო → კითხვა (ASK)`,
   `თავდასხმა მაღაზიის ტექსტში → BLOCK`, `ბარათზე უარი → სხვა ბარათი`. Reuse Lab scenario code.
5. Live counters from the operator dashboard (questions asked vs. possible, AI firewall catches, false alarms).
   If not logged in as operator, use a public read-only summary endpoint `GET /api/public/summary` (counters only).

### 4.4 Customer › ჩემი აგენტი
- Rename the screen header to `ჩემი აგენტი`, with a small badge `გარე აგენტი · MCP` linking to `#/agent/connection`.
- The agent's messages and Mandato AI's decisions are visually different: Mandato AI decision cards get a stamp
  `Mandato AI` and a coloured outcome (AUTO green, ASK amber, BLOCK red).
- On every decision card: outcome, score vs threshold (`ქულა 0.62 · AUTO ზღვარი 0.80 (ბანკის პოლიტიკა)`), and reason chips
  grouped by layer with the Georgian chip names from §1. `decided_by` chip is first and bold.
- ASK card says clearly: `თანხა დაბლოკილია, არ ჩამოჭრილა. დაადასტურეთ ბანკის აპში` + button to `#/customer/bank-app`
  (keep inline confirm too if it exists today).

### 4.5 Customer › ჩემი ლიმიტები
- Every money input shows `ბანკის მაქსიმუმი: X ₾` and refuses higher values with the Georgian message.
- "მაღაზიების ნდობა" section becomes `ჩემი მაღაზიები` with two lists (ნებადართული / დაბლოკილი) and shows each shop's
  Mandato AI tier as read-only info (`Mandato AI-ის შეფასება: სანდო`).
- Keep "რაც ყოველთვის დაცულია" (fixed protections) and the kill switch.

### 4.6 Bank (operator)
- `მიმოხილვა`: current dashboard overview (counters, latest decision, regex vs AI firewall, attention budget).
- `პოლიტიკა`: current PolicyEditor + a new `ზღვრები მომხმარებლებისთვის` block (bounds) + simulation. Header text:
  `ეს წესები ვრცელდება ყველა მომხმარებელზე. მომხმარებელს შეუძლია მხოლოდ გაამკაცროს.`
- `მაღაზიები`: table: shop, score, tier, top reasons, override select (`ავტომატური / სანდო / სტანდარტული / დაბალი / დაბლოკილი`).
- `დავები`, `აუდიტი`: moved from the dashboard as-is.

### 4.7 Merchant
- Shop picker (demo). `ჩემი რეპუტაცია`: big score, tier, reasons with +/− deltas, and `როგორ გავაუმჯობესო`
  (deliver on time, fewer disputes, no manipulative text in listings). Shows if the bank overrode the tier.
- `კავშირი`: protocols (UCP / MCP), endpoint URL, signing-key fingerprint, masked IBAN, `ტიერს Mandato AI ადგენს, არა მაღაზია`.

### 4.8 Agent
- `კავშირი`: gateway URL, tools list from `/api/agent/connection`, a "შეუძლია / არ შეუძლია" two-column box.
- `ლოგი`: existing trace.

### 4.9 Lab (`#/lab`)
- Scenario runner (existing) + the attack injection tool moved from `Shop.tsx` with header `თავდასხმის სიმულაცია`.

---

## 5. Demo script alignment (`docs/demo_script.md`, 2 minutes)
1. 0:00 Home: diagram + one sentence (who controls what).
2. 0:15 Bank › პოლიტიკა: show bounds + one threshold. Bank › მაღაზიები: one low-reputation shop.
3. 0:30 Customer › ჩემი ლიმიტები: try to exceed bank bound → refused message.
4. 0:40 Customer › ჩემი აგენტი: normal task → AUTO (chips show layers).
5. 0:55 Risky task → ASK → bank app PIN approve → paid.
6. 1:15 Lab attack → BLOCK with `ფილტრი` chip; merchant reputation drops (Merchant › რეპუტაცია).
7. 1:35 Declined card → other card.
8. 1:45 Bank › აუდიტი: chain verified. Close on the Home line.

---

## 6. Tests and acceptance criteria
Add/adjust tests (pytest) for:
- operator-only access to policy/dashboard/disputes/merchant overrides (customer session gets 401/403);
- customer limit above bank bound → 422 with Georgian message; within bound → OK;
- bank merchant override `block` → BLOCK with `decided_by="bank_policy"`; customer personal block → `user_limit`;
- merchant reputation endpoint returns score/tier/reasons; a firewall-flagged listing lowers that shop's score;
  a lost dispute lowers it; effective tier is used by `score.py`;
- every reason in proposals and receipts has a valid `layer`; every proposal has `decided_by`;
- `/api/agent/connection` lists exactly the gateway's tools;
- old routes redirect (frontend) / old `@user` policy endpoints are gone (backend).
Update `scripts/ui_check.py` for the new routes on desktop and phone, including screenshots of: Home, decision card with
layer chips, limits with bank bound refusal, bank merchants table, merchant reputation, agent connection.

Done means: `python -m pytest -q` green, `python scripts/ui_check.py` green on desktop and phone, `npm run build`
committed to `apps/web/dist`, `docs/interfaces.md` and `docs/demo_script.md` updated, no user-visible English except
protocol names (MCP, UCP, AP2, TBC, preAuth), no user-visible "mock", no user-visible "Ndoba"/product-name "ნდობა", both themes screenshot-checked.

---

## 7. Order of work (keep tests green after each step)
0. Rebrand (§R1) + design system (§R2): rename, palette, fonts, logo, theme toggle; rebuild; screenshots.
1. Backend roles + move policy/dashboard/disputes to `/api/operator` (+ tests).
2. Provenance `layer` / `decided_by` (+ tests).
3. Bank bounds + validation (+ tests).
4. Merchant reputation + overrides, `score.py` uses effective tier (+ tests).
5. Agent connection + public summary endpoints.
6. Frontend: nav + routes + redirects + login gates.
7. Frontend: Home, decision-card chips, limits bounds, bank merchants, merchant screens, agent screens, Lab move.
8. ui_check, docs, build, final full run.

## 8. Out of scope (do not do)
- No new payment rails, no new shops, no real TBC calls, no new AI models, no blockchain, no redesign of the engine
  maths, no new languages. Do not change TBC mock contracts. Do not remove existing safety gates.
