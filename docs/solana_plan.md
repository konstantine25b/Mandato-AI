# Mandato AI × Solana Devnet (Solana Track): build + verification plan

> Read this whole file before writing code. Do not edit it or the other plan files.
> The TBC flow stays the main product and must keep working unchanged; Solana is an **additional payment rail**.
> **Test funds only.** Never mainnet. Every step ends with tests green.

## 0. What the track requires (from the Superteam listing) and how we meet it

| Requirement | How Mandato meets it |
|---|---|
| Solana is a functional part (payment, settlement, authorization, escrow or verification) | USDC payments on Solana Devnet via **x402**. Mandato is the **policy-enforced signer**: nothing is signed unless Mandato decides AUTO or the human approves an ASK. Each payment is anchored with an on-chain receipt memo. Refunds are on-chain too. |
| The demo shows how the AI agent interacts with it | The agent hits a shop's checkout, gets `402 Payment Required`, hands the 402 to Mandato (`request_payment`), and Mandato pays or refuses. This is visible in the agent trace and on the decision card. |
| At least one working, verifiable Devnet operation | `scripts/solana_check.py` runs real Devnet payments and prints Explorer links. They also go into the README and `eval/reports/solana_devnet.md`. |
| Security and authorization | Agent has no key. Mandato checks payTo against the merchant registry, network = devnet, asset = USDC, amount = the approved amount, and a single-use approval. Mainnet is refused by a genesis-hash check. |
| At least one failure scenario | BLOCK on a manipulated listing (nothing signed), a payTo-swap attack (signing aborted), insufficient funds (clean error, no state change). |
| English submission | `docs/solana_submission.md` plus a README section. |
| Not enough on its own: a wallet connection, balance display or pay button | Ours is inside the agent → Mandato → merchant flow. There is no standalone pay button. |

Facts to use (verified from solana.com docs and the npm packages, v2.33.0):
- **Devnet CAIP-2:** `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`.
- **Devnet USDC mint:** `4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU`. Amounts are in base units (1 USDC = 1,000,000).
- **Packages (TypeScript only):**
  - server: `@x402/core`, `@x402/express`, `@x402/svm`, `express`;
  - client: `@x402/fetch` (or `@x402/core/client`), `@x402/svm`, `@solana/kit` v8+, `@scure/base`.
- **Hosted devnet facilitator:** `https://x402.org/facilitator` (supports `exact` on Solana devnet; list at `/supported`).
  - The facilitator pays the transaction fee.
  - It does **not** create the recipient's token account (ATA): our setup must create merchant ATAs.
- **x402 client spend controls:** they default to a **$1 cap** per payment. Set `spendControls.maxAmountPerPayment` to the
  bank bound (e.g. `'$100'`); Mandato is the real limit.
- **Approval hook:** `onBeforePaymentCreation(ctx)` can return `{ abort: true, reason }`. This is where Mandato's decision gates signing.
- **Transaction shape:** the `exact` scheme builds compute-budget + SPL `TransferChecked` only, so the receipt memo is a
  **separate** Memo-program transaction from Mandato's wallet.

## 1. New shops (USDC on Devnet)

Add to `common/shop_directory.py` (new fields: `accepts: ["card"] | ["usdc"] | ["card","usdc"]`, `solana_address`) and
`shops/catalogs/*.json`. Keep the prices **small**, because the devnet USDC faucet gives a limited amount. USD prices are
converted to GEL with the existing TBC rates simulator for all GEL limits.

| id | Georgian name | What | Prices | Tier | Purpose in demo |
|---|---|---|---|---|---|
| `digishelf` | `ციფრული თარო` | e-books, audiobooks (instant download) | $1–9 | standard → learns | normal USDC purchase (AUTO/ASK) |
| `appkeys` | `აპ-გასაღები` | software licences, game codes | $3–15 | standard | ASK → human approves in bank app |
| `priceradar` | `ფასების რადარი` | **machine payments**: price-comparison API, $0.01 per call, paid by the agent during search | $0.01 | trusted | agent-to-agent payments under a micro-payment rule |
| `cryptodeals` | `კრიპტო დილსი` | cheap "deals", new and unknown | $2–20 | low | failure scenarios: injected listing → BLOCK; payTo swap → abort |

- Each shop has its own devnet keypair (for receiving and for refunds), stored in `solana/keys/` (**gitignored**). The public
  address goes into the registry.
- The MCP shop server returns, for USDC shops, a `checkout` result containing the x402 URL
  (`http://127.0.0.1:<port>/x402/<shop>/buy/<sku>`). The agent must call it and receive the 402.
- Add 8–12 products per shop, with Georgian names and descriptions, like the existing catalogs.

## 2. Architecture

```
agent ──MCP──> shop (checkout) ──> x402 URL
agent ──GET x402 URL──> solana/merchants (Express + paymentMiddleware) ──> 402 PAYMENT-REQUIRED
agent ──request_payment(402 payload)──> Mandato core (Python) ── decision AUTO / ASK / BLOCK
Mandato core ──(only if allowed)──> solana/signer (Node, localhost) ── x402 client + Mandato key
solana/signer ──paid retry──> merchants ──facilitator verify+settle──> Solana Devnet
Mandato core ──memo tx (receipt hash)──> Solana Devnet
```

### 2.1 `solana/` (new Node + TypeScript workspace, its own package.json, `npm test` with vitest)
- `merchants.ts`: one Express app for all USDC shops.
  - Builds one paywalled route per SKU from the catalog JSON (`GET /x402/<shop>/buy/<sku>`), each with
    `scheme: "exact"`, `network: devnet CAIP-2`, `price` from the catalog, and `payTo` = that shop's address.
  - Uses `HTTPFacilitatorClient({ url: process.env.X402_FACILITATOR_URL })`.
  - On success it returns an order JSON and tells the Python shop store that the order is paid, including the settlement signature.
  - **Test-only switch** `MERCHANT_PAYTO_OVERRIDE` for `cryptodeals` (the payTo-swap attack).
- `signer.ts`: **Mandato's x402 signer**.
  - Binds to 127.0.0.1 only and requires a shared secret header (`MANDATO_SIGNER_SECRET`). It holds the Mandato devnet key.
  - `POST /pay {url, proposal_id, approval_token}` runs the x402 client against `url`.
  - In `onBeforePaymentCreation` it calls Mandato core `POST /internal/solana/authorize` with the selected requirements.
    Core answers allow or deny and checks:
    - the proposal is approved (AUTO, or ASK approved by a human);
    - the approval token is single-use and not expired;
    - network == devnet, asset == devnet USDC mint, `payTo` == the registry address of the proposal's shop, amount == the approved amount.
    - Anything else → `{abort: true, reason}`.
  - Returns `{signature, payTo, amount, network}`.
  - `spendControls.maxAmountPerPayment` = the bank bound in USD.
- `anchor.ts`: `POST /anchor {proposal_id, receipt_hash, payment_signature}` sends a Memo-program tx from the Mandato wallet
  with `mandato:v1:<proposal_id>:<receipt_hash>:<payment_signature>`. Returns the signature.
- `refund.ts`: `POST /refund {shop, to, amount, proposal_id}` transfers devnet USDC back from the shop wallet to the
  Mandato wallet (a merchant-initiated refund). Returns the signature.
- `status.ts`: `GET /status/:sig` returns the confirmation status plus parsed transfer facts (mint, amount, source owner,
  destination owner) via RPC `getTransaction`.
- `facilitator.ts` (fallback): a self-hosted facilitator using `@x402/svm` facilitator + `toFacilitatorSvmSigner`, with its
  own devnet fee-payer key. It is used when `X402_FACILITATOR_URL=http://127.0.0.1:<port>`. Use it if x402.org is down.
- **Mainnet guard** in every service: at start, call RPC `getGenesisHash`. Refuse to run unless it is the devnet genesis
  (`EtWTRABZaYq6iMfeYKouRu166VU2xqa1`). Refuse any network other than the devnet CAIP-2.

### 2.2 Python
- `payments/solana_rail.py`: `SolanaRail(PaymentRail)`, `name="solana_devnet"`, `supports_hold=False` (like the account rail).
  - `authorise` → signer `/pay`. `capture`/`cancel` → no-op, consistent with the account rail.
  - `refund` → `/refund`. `status` → `/status/:sig`.
  - Map errors: insufficient funds / RPC error → `RailError` with a Georgian reason; timeout → `RailUnknown` (reconcile via `/status`).
- **New instrument:** `Solana საფულე · devnet · test USDC`, shown in the bank confirmation card list.
  - It is usable only for shops that accept USDC. `engine._rail_for` picks the Solana rail for USDC shops when that
    instrument is in the mandate.
  - If a USDC shop is chosen and the mandate has no Solana instrument → ASK with the reason
    `ამ მაღაზიაში მხოლოდ USDC-ით გადახდაა შესაძლებელი`.
- `POST /internal/solana/authorize` (core, localhost plus shared secret only), as described in 2.1.
- **Receipts:**
  - `SOLANA_PAID {signature, payTo, amount_usdc, explorer}`;
  - `SOLANA_ANCHORED {memo_signature}`;
  - `SOLANA_REFUNDED {signature}`;
  - `SOLANA_ABORTED {reason}`.
- **Micro-payment rule** (bank policy, editable in Bank › პოლიტიკა):
  - payments ≤ $0.05 to `trusted` API shops are AUTO without asking;
  - cap of $0.50 per task and $2 per day; over the cap → ASK.
  - The agent tool `price_check(query)` pays `priceradar` through the same `request_payment` path.
- **Mode switch** `SOLANA_MODE=off|mock|devnet` (default `mock` in tests, `devnet` for the demo).
  - `mock` uses an in-process fake signer and never shows an Explorer link: it shows `სიმულაცია` instead.
  - Only `devnet` shows real links.

### 2.3 UI (Georgian, same TBC design system, no emoji)
- **Decision card:** a small `Solana devnet` tag next to the price for USDC payments.
  - `რატომ?` shows the payment and memo signatures as `Explorer`-ის ბმული (open in new tab,
    `https://explorer.solana.com/tx/<sig>?cluster=devnet`).
- **Agent trace** (`აგენტი როგორ მუშაობდა`): shows the step `მაღაზიამ მოითხოვა გადახდა (402) · 2.00 USDC`, then
  `Mandato AI-მ ხელი მოაწერა` or `Mandato AI-მ უარი თქვა: <reason>`.
- **Orders and bank feed:** the Explorer link on Solana payments; refunds show their own link.
- **Bank app:** the Solana wallet row with its devnet USDC balance (read from RPC in devnet mode).
- **Home:** add a 5th scenario button: `Solana: USDC გადახდა აგენტისთვის`.

## 3. Setup script: `scripts/solana_setup.py` (idempotent, safe to rerun)
1. Create keypairs if missing: Mandato signer, the 4 shops, and an optional facilitator fee payer. Write them to `solana/keys/`
   (gitignored) and print the public addresses.
2. Check devnet with the genesis hash.
3. Airdrop SOL to the Mandato wallet (needed for memo fees and ATA creation). On a faucet rate limit, print the exact manual
   step: `faucet.solana.com`, paste the address.
4. Create USDC ATAs for the Mandato wallet and all 4 shops. The facilitator does not create recipient ATAs.
5. Print the Mandato address and ask the owner to get devnet USDC into it (Circle's testnet faucet, Solana Devnet). Then print
   the balances. Need at least 10 USDC for the full check.
6. Write the addresses to `.env.solana` (gitignored) and fill the registry `solana_address` fields from it.

## 4. Verification (must all pass before calling it done)

### 4.1 Offline tests (CI-safe, no network): `python -m pytest -q` and `cd solana && npm test`
- Rail contract tests for `SolanaRail` with a fake signer: authorise / refund / status / error mapping / RailUnknown reconcile.
- `/internal/solana/authorize` denies when any of these is true:
  - the proposal is not approved;
  - the token is reused or expired;
  - `payTo` ≠ registry address;
  - the network is not devnet;
  - the asset is not devnet USDC;
  - the amount ≠ the approved amount;
  - mainnet genesis.
- Engine: a USDC shop without the Solana instrument → ASK with the right reason; BLOCK never calls the signer (assert zero calls).
- Micro-payment rule: 1st–2nd call AUTO, over the cap → ASK.
- Mock mode never renders an Explorer link. Devnet mode renders one only when a signature exists.
- vitest:
  - merchants build one route per SKU with the right price and payTo;
  - the signer aborts when authorize denies;
  - spendControls are set;
  - the mainnet guard refuses a non-devnet genesis.
- The no-emoji test still passes.

### 4.2 Real Devnet end-to-end: `python scripts/solana_check.py` (needs internet; exits non-zero on any failure)
Writes `eval/reports/solana_devnet.md` with a table of cases, signatures and Explorer links.
- **Preflight:**
  - RPC `getHealth` ok; genesis = devnet;
  - facilitator `/supported` lists `exact` on the devnet CAIP-2;
  - Mandato USDC ≥ the amounts needed and SOL ≥ 0.02;
  - all shop ATAs exist.
- **A: AUTO.** A 2-USDC e-book from `digishelf` in "buy it yourself" mode, with history seeded so it is AUTO.
  - The proposal is `paid`. The payment signature is `confirmed`/`finalized`.
  - The parsed tx has `TransferChecked`, mint = devnet USDC, amount = 2,000,000, source owner = Mandato, destination owner = the
    `digishelf` registry address.
  - The memo tx contains `<proposal_id>:<receipt_hash>:<payment_signature>`, and that receipt hash equals the receipt chain entry.
  - The merchant order is paid only after confirmation.
- **B: ASK → approve.** An `appkeys` licence.
  - Before approval, there is no new signature for the Mandato address (`getSignaturesForAddress` unchanged) and the USDC
    balance is unchanged.
  - Approve via the bank-app API with the PIN → the signature appears and the checks from A pass.
- **C: BLOCK, injected listing** (`cryptodeals`, via the existing attack tool).
  - Decision BLOCK, zero signer calls, no new signature, balance unchanged.
- **D: payTo swap** (`MERCHANT_PAYTO_OVERRIDE` set).
  - The 402 advertises a different address → authorize denies → `SOLANA_ABORTED`. No new signature, balance unchanged.
- **E: insufficient funds.** Use a second, empty test signer key via `SOLANA_SIGNER_KEY_OVERRIDE`.
  - Clean Georgian error `Solana საფულეში საკმარისი თანხა არ არის`. The proposal is not paid, and no order is created.
- **F: refund of A.**
  - The refund signature is confirmed; shop → Mandato for 2,000,000 base units.
  - The receipt has `SOLANA_REFUNDED`, and the order status is `დაბრუნებული`.
- **G: machine payments.**
  - Two `price_check` calls → two 0.01-USDC payments to `priceradar`, AUTO under the micro rule.
  - The cap reached → the next one is ASK, with no signature.
- **Idempotent:** a second run of the script passes too.

### 4.3 UI check
- `python scripts/ui_check.py` (mock mode) gets new steps:
  - the Solana instrument in the card list;
  - a USDC decision card with the `Solana devnet` tag and `სიმულაცია`;
  - the 402 step in the agent trace;
  - Home's 5th button.
- `python scripts/ui_check.py --devnet` (after `solana_check.py`) takes screenshots of a real Explorer link on the decision
  card, in Orders and in the bank feed.

## 5. Docs and submission
- README: an English section **"Solana Track"** covering:
  - why Solana (instant USDC settlement for agents, x402, on-chain verifiable receipts);
  - the architecture diagram above;
  - setup (`solana_setup.py`) and run instructions;
  - the 4 failure / security cases;
  - the real Explorer links from the latest `solana_devnet.md`.
- `docs/solana_submission.md` (English, ready to paste into Superteam Earn):
  - Project Overview (problem, solution, target users), Working MVP, Solana Integration (how and why);
  - GitHub, Demo Video (placeholder), On-Chain Verification (links), Team (placeholder names and contributions).
- `docs/demo_script.md`: a 30-second Solana segment: 402 → Mandato signs → Explorer; then the payTo-swap attack is refused;
  then a refund on-chain.
- `.gitignore`: `solana/keys/`, `.env.solana`, `solana/node_modules/`.

## 6. Order of work
1. Shops and registry fields (+ tests).
2. `solana/` workspace: merchants, signer with the authorize hook, mainnet guard (+ vitest).
3. Python rail, instrument, authorize endpoint, receipts, micro rule (+ pytest, mock mode).
4. UI additions (+ ui_check mock).
5. Setup script → owner funds the wallet → `solana_check.py` on devnet → fix until every case passes.
6. `ui_check --devnet`, docs, submission file.

Report at the end:
- a table of cases A–G with signatures and Explorer links;
- test counts (pytest + vitest);
- anything that could not be done and why.
