# Mandato AI: manageable USDC store (merchant console for the Solana shops)

> Do this after docs/solana_plan.md (A–G pass) and docs/crypto_ui_plan.md. Do not edit this or the other plan files.
> The stores are **our own fictional shops** (ციფრული თარო, აპ-გასაღები, ფასების რადარი, კრიპტო დილსი). Do not copy any real
> crypto store's name, logo or look. "Exact" means it behaves like a real x402 merchant: real 402 headers, real devnet
> settlement, real reconciliation. Georgian UI, TBC design system, no emoji, simple screens.

## 1. Why
Superteam's suggested directions include merchant checkout and payment reconciliation, and escrow, refunds and dispute
resolution. Today the merchant side is a read-only reputation page. A real merchant console shows both ends of an agent
payment: the agent pays, and the merchant sees it settle, fulfils the order, and can refund on-chain.

## 2. `მაღაზია` seat: for USDC shops it becomes a small console (card shops keep today's page)
Merchant login (`merchant` role, already exists) → shop picker → 4 sub-tabs:

1. **`შეკვეთები`** (default): incoming orders from x402 settlements.
   - Columns: time, product, amount `USDC (≈ ₾)`, buyer (the short Mandato wallet address), status, Explorer link.
   - Status words:
     `გადახდილი (დადასტურებული)` → `მიწოდებული` → `დაბრუნებული`; failed or aborted attempts are shown greyed.
   - Digital goods deliver automatically: the order shows the generated licence key or download link.
   - Row action `თანხის დაბრუნება` (full or partial amount). It does an on-chain refund from the shop wallet via the existing
     `solana/refund.ts`. The receipt chain and the customer's order update; the Explorer link is shown.
   - Customer refund requests (from the customer's `შეკვეთები › დაბრუნება`) appear here as `დაბრუნების მოთხოვნა` with
     `დაბრუნება` / `უარი + მიზეზი`. A refusal opens a dispute that the bank sees in `ბანკი › დავები` (existing flow).
2. **`კატალოგი`**: list, add and edit products: name, description, category, price in USDC, stock (or `შეუზღუდავი`
   for digital), active on/off.
   - Changes update the x402 routes **without a restart**. The paywall reads prices from the store at request time, or
     rebuilds routes on change.
   - Validation: price > 0 and ≤ 100 USDC (demo cap), name required.
   - Editing a price never changes an order already paid.
3. **`საფულე`**: the shop's devnet wallet:
   - short address with copy and Explorer buttons, live USDC and SOL balances;
   - the USDC token account status (`შექმნილია ✓`);
   - **reconciliation**: today's settled total from our orders vs the on-chain incoming total for the same period. Show
     `ემთხვევა ✓` or the difference, with the transactions that don't match.
4. **`პარამეტრები`**:
   - accepted asset (USDC devnet, read-only), network (Devnet, read-only), facilitator (x402.org / own fallback, read-only status);
   - the **receiving address**: read-only here, with the note `მისამართის შეცვლა ბანკის დადასტურებას საჭიროებს`.
     - A change request goes to `ბანკი › მაღაზიები` for approval.
     - Until it is approved, Mandato keeps the old registry address. Any 402 that advertises the new address is refused
       (the existing payTo check). This is the payTo-swap defence, shown as a real merchant-side process.

The existing reputation card stays at the top of the console (score, tier, top reasons).

## 3. Bank side
- `ბანკი › მაღაზიები`: a `მისამართის ცვლილება` request row with `დადასტურება` / `უარყოფა`. Both are written to the receipt chain.
- The dispute flow is unchanged and now also covers USDC orders.

## 4. Data and API (Python core + solana/ services)
- Store tables: products, orders (with `settlement_signature`, `refund_signatures[]`, `delivery`), refund requests,
  and address change requests. Reuse the existing tables where they fit.
- Endpoints under `/api/merchant/{shop}/...` for orders, refunds, catalog CRUD, wallet and reconciliation, and settings
  plus the address-change request. Add `/api/operator/merchants/{shop}/address-change/{id}` approve or reject.
- The paywall (`solana/merchants.ts`) reads the current price and stock per SKU at request time from the core API.
  Inactive or out-of-stock SKUs answer 404 / 409 instead of 402.

## 5. Verification
- **pytest:**
  - catalog CRUD and validation; a price change applies to the next 402 but not to paid orders;
  - stock decrements; out of stock → no 402;
  - refund full and partial (mock rail), and a refund can't exceed the paid amount;
  - a refund request → refuse → dispute appears for the bank;
  - address change: pending → old address still enforced → approve → new address accepted, reject → stays old;
  - reconciliation math.
- **vitest:** the paywall uses the live price and stock, and answers 404 / 409 correctly.
- **Devnet** (extend `scripts/solana_check.py`, new cases):
  - **H:** the merchant changes a price → the agent buys at the new price → the on-chain amount equals the new price.
  - **I:** a merchant-initiated partial refund lands on-chain for the right amount.
  - **J:** reconciliation shows `ემთხვევა ✓` after cases A–I.
- **ui_check** (desktop + phone, day + night): the four console tabs, the refund dialog, the catalog edit, the
  reconciliation, and the bank's address-change approval.
- **Report:** what changed, the new test counts, and cases H–J with Explorer links.
