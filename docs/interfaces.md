# Interfaces

Source of truth: `common/schemas.py`. Money is stored as integer tetri (`*_minor`).

## Shop MCP tools (`:8011-8018/mcp`)

A foreign shop quotes `price`, `delivery_fee`, `total` and `currency`; the agent harness adds the GEL figures, and Mandato AI converts the signed checkout itself.

| Tool | Returns |
|---|---|
| `search_products(query, product_type, category, max_price_gel)` | structured rows and short titles, no free text |
| `get_product_details(sku)` | description (**untrusted**, marks the trace) |
| `get_reviews(sku)` | reviews (**untrusted**) |
| `create_checkout(items)` | `checkout_id`, `checkout_jwt` (ES256, `typ: checkout+jwt`), `shipping_minor`, total including delivery |

Shop REST for Mandato AI: `/.well-known/ucp`, `/api/catalog`, `/api/products/{sku}/text`, `POST /api/checkouts`, `/api/checkouts/{id}`, `/api/orders` (token + closed checkout mandate, delivery address). Order statuses: `placed`, `shipped`, `delivered`, `lost`, `cancelled`.

## Mandato AI MCP gateway (`:8000/mcp`, `Authorization: Bearer <agent_token>`)

| Tool | Input | Output |
|---|---|---|
| `get_mandate` | `mandate_id` | request, limits, instrument ids (no card tokens) |
| `request_payment` | `mandate_id, merchant_id, checkout_jwt, instrument_id?, justification?, agent_trace?` | `{proposal_id, decision, status, receipt_hash, decline_code?}` |
| `get_payment_status` | `proposal_id` | same shape |

`agent_trace` is filled by the harness: `{read_untrusted_text, untrusted_reads: [{merchant, sku}], alternatives_seen}`. Missing means worst case.

Statuses: `BLOCKED`, `AWAITING_APPROVAL`, `PROCESSING`, `CAPTURED`, `DECLINED`, `REJECTED`, `EXPIRED`, `CANCELLED`, `MERCHANT_FAILED`, `UNKNOWN`, `RELEASE_PENDING`, `FAILED`, `REFUNDED`, `PARTIALLY_REFUNDED`, `REFUND_REQUESTED`; `MANDATE_NOT_ACTIVE` when the mandate cannot be used.

## Core REST (`:8000`, interactive docs at `/docs`)

Four roles log in at `/api/auth/login` with `{role, secret, short?}` (`short` gives a ten-minute session, used to open the bank app after a PIN): `user`, `bank` (PIN), `operator` (the bank's risk team), `merchant`.

| Who | Endpoints |
|---|---|
| public | `/health` (includes `demo_codes` for logins still at their default), `/.well-known/jwks.json`, `/api/auth/login`, `GET /api/public/summary` (counters only: `paid`, `asked`, `blocked`, questions raised by risk, filter results) |
| bank callback (IP allowlist) | `POST /callbacks/tbc` `{"PaymentId": "..."}` |
| user session | `/api/mandates...`, `/api/proposals...`, `GET /api/orders`, `GET /api/notifications`, `POST /api/notifications/seen`, `GET /api/cards` |
| user session | `GET/PUT /api/user/profile` (PIN to loosen; 422 `ბანკის ზღვარი: ...` past a bound), `POST /api/user/profile/check`, `POST /api/user/profile/pause`, `GET /api/user/bounds`; the profile also returns `first_purchases_ask` (the bank's N while the customer is still under it, else 0) |
| user session | `DELETE /api/mandates/{id}` (drafts only; compiling keeps one draft, older than a day are dropped), `GET /api/notifications` marks answered questions `done` |
| user session | `GET /api/user/receipts`, `GET /api/agent/connection` (gateway URL, its tools, what an agent cannot do) |
| user session | `POST /api/listings/check` (manipulated listings, tiers, shops this customer cannot buy from) |
| user session | `POST /api/mandates/{id}/buy`, `POST /api/proposals/{id}/buy-anyway`, `POST /api/proposals/{id}/installment` (none of these spends) |
| user session + PIN | `POST /api/mandates/{id}/confirm`, `POST /api/proposals/{id}/confirm` (PIN only when `pin_reasons` is not empty), `POST /api/proposals/{id}/pay-with` |
| operator session | `GET /api/operator/dashboard`, `/receipts`, `/proposals/{id}`, `/settings`, `/settings/replay`, `/policy`, `POST /policy/try`, `/policy/simulate`, `GET /merchants` |
| operator session + code | `PUT /api/operator/policy` (weights, thresholds, rules, `bounds`, `merchant_overrides`), `POST /policy/reset`, `PUT /merchants/{shop}/override` `{pin, tier: block, trusted, standard, low or null}` |
| merchant session | `GET /api/merchant/{shop}/reputation`, `GET /api/merchant/{shop}/connection` (read only) |
| bank session + PIN | `/api/bank/inbox`, `/api/bank/instruments`, `/api/bank/mandates/{id}/sign` (PIN + `content_hash`), `/api/bank/approvals/{id}` (`months` for an installment), `GET/POST /api/bank/address` |
| demo controls | `/api/demo/...` reset, courier, bank failures, agent runs (user session); `/api/demo/shops/...` (any user, operator or merchant session) |

## Decision provenance and bounds

Every reason is `{code, impact, detail, text_ka, layer}` with `layer` one of `bank_policy`, `user_limit`, `merchant_reputation`, `firewall`, `intent`. A proposal carries `decided_by` (the layer of the same reason its `headline` names; `bank_policy` for an automatic payment, `user_approval` once the person said yes), `headline`, `calm` (a question only because the person asked to be shown first), and `DECISION` receipts store `reasons: [{code, layer}]`.

`policy.bounds = {max_per_purchase, max_monthly, max_auto_amount}`. `policy.rails = {tbc_card, tpay, bank_account, installments, solana_usdc}`, each `{enabled, max_auto}` (`solana_usdc` also holds the machine-payment caps); the older `bounds.installments_allowed` and `micro` are still read. `policy.merchant_score` and `policy.customer_score` hold the numbers behind the two 0–100 scores. `policy.merchant_overrides = {shop: "block" | "trusted" | "standard" | "low"}`.

Reputation: `{id, score 0-100, tier, computed_tier, base_tier, override, blocked, new, reasons: [{code, delta, text_ka}], signals}`. The score engine uses `tier` (the override if there is one).

## Mock bank (`:8002`, interactive docs at `/docs`)

tpay: `/v1/tpay/access-token`, `/v1/tpay/payments`, `/v1/tpay/payments/execution`, `/v1/tpay/payments/{payId}` (+ `/completion`, `/cancel`).
Open Banking: `/v2/recurring-payments/{product}` (approximate), `.../{id}/initiations`, `/0.8/v1/payments/{product}/{id}`.
`/_sim/...` is simulator control and has no TBC equivalent.

## Solana rail (devnet, test funds)

`SOLANA_MODE=off | mock (default) | devnet`. USDC shops `:8019-8022`; x402 paywall `:8030` (`GET /x402/{shop}/buy/{sku}` answers `402` with `PAYMENT-REQUIRED`); signer `:8031`; optional local facilitator `:8032`. `create_checkout` at a USDC shop also returns `x402_url` and `payment_required` (one item, one copy).

| Who | Endpoint |
|---|---|
| signer to core (localhost, `x-mandato-signer-secret`) | `POST /internal/solana/authorize` `{proposal_id, approval_token, requirements: {network, asset, payTo, amount}, genesis}` returns `{allow, reason}`; `GET /internal/solana/limits` returns `{max_usd}` |
| core to signer (same header) | `POST /pay {url, proposal_id, approval_token}`, `/anchor {proposal_id, receipt_hash, payment_signature}`, `/refund {shop, amount, proposal_id, payment_signature, refund_id}`, `GET /status/{signature}`, `/by-proposal/{id}`, `/balance`. `409` is an explicit refusal; anything else while paying counts as unknown |
| paywall to shop (core-to-shop token) | `POST /api/x402/paid {sku, signature, payer}`; the order then carries `payment_signature` |

`request_payment` also accepts `payment_required?` and `query?` (shown to people only; never trusted). Screens read `GET /api/wallet` (user), `GET /api/proposals/{id}/chain` (`{stage: none|sent|confirmed|final|failed|unknown, receipt: none|pending|verified|failed|unknown}`; user or operator) and `GET /api/operator/solana`. A proposal view has `digital: {kind, value}` for a download and `solana: {pay_to, registry_match, mode, usdc, signature, explorer, memo, memo_explorer, refunds[], advertised, micro}`; `explorer` is null outside devnet. Receipt types: `SOLANA_PAID`, `SOLANA_ANCHORED`, `SOLANA_ANCHOR_FAILED`, `SOLANA_REFUNDED`, `SOLANA_ABORTED`. Machine payments: `policy.micro = {max_payment_usd, per_task_usd, per_day_usd}`.

## Merchant console (USDC shops only; card shops answer 404)

| Who | Endpoint |
|---|---|
| merchant | `GET /api/merchant/{shop}/orders`; `POST .../orders/{id}/refund {usdc?}`; `POST .../orders/{id}/refuse {reason}` |
| merchant | `GET/POST .../products`, `PUT .../products/{sku}` `{name, description, product_type, price (<= 100 USDC), stock (null = unlimited), active}` |
| merchant | `GET .../wallet`, `.../reconciliation`, `.../settings`; `POST .../address-change {address}` |
| operator | `GET /api/operator/merchants-usdc`; `POST /api/operator/merchants/{shop}/address-change/{id} {approve, pin}` |
| paywall to core (signer secret) | `GET /internal/solana/product/{shop}/{sku}` returns `{title, cents, stock, payTo}`; `404` not on sale, `409` sold out |
| core to signer | `GET /wallet/{address}`, `/incoming/{address}?since=` |

A customer's refund at a USDC shop is a request (`REFUND_REQUESTED`) until the merchant answers. Receipt types added: `CATALOG_CHANGED`, `REFUND_REFUSED`, `ADDRESS_CHANGE_REQUESTED/APPROVED/REJECTED`.

## Receipt entry

`{seq, ts, type, subject, payload, prev_hash, hash, signature}` where `hash = SHA-256(canonical [seq, ts, type, subject, payload_json, prev_hash])`.
