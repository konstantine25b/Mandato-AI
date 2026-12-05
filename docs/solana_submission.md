# Solana track submission: Mandato AI

## Project Overview

Mandato AI is "3-D Secure for AI agents": a control layer between a shopping agent and money. The person authorises once in Georgian; for every payment Mandato AI decides **AUTO**, **ASK** or **BLOCK**. On Solana it is the **policy-enforced signer** for x402 payments in USDC: the agent can only propose, and nothing is signed unless the exact shop address, token, network and amount have been approved.

Target user: a Georgian bank offering its customers safe agent payments for digital goods and machine-to-machine API calls.

## Working MVP

* Georgian request, formal limits, one PIN confirmation with the wallet `Solana საფულე · devnet · test USDC`.
* An agent that finds digital goods over MCP, receives `402`, and asks Mandato AI.
* Automatic, asked and blocked payments; micro-payments for a price API with a per-task and per-day cap.
* A merchant console: orders, live catalog, full and partial refunds, wallet reconciliation, bank-approved address changes.
* On-chain receipts (memo) and on-chain refunds; Explorer links in the decision card, orders and the bank's feed.
* Real on devnet: transfers, memos, refunds. **Mocked:** shops, products, delivery, bank, cards. **Test funds only, never mainnet.**

## Solana Integration

| Piece | How |
|---|---|
| Payment | x402 v2, scheme `exact`, network `solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1`, devnet USDC `4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU`, facilitator `https://x402.org/facilitator` |
| Control | `onBeforePaymentCreation` calls the core, which answers once per approval; the library's spend cap is set to the bank's maximum |
| Receipts | SPL Memo: `mandato:v1:<proposal>:<receipt hash>:<payment signature>` |
| Refunds | `TransferChecked` signed by the shop, fee paid by Mandato AI |
| Safety | genesis-hash check refuses any network but devnet; uncertain payments are reconciled, never blindly repeated |
| Code | `solana/` (Node, TypeScript), `payments/solana_rail.py`, `core/solana.py` |

Run: see README, section "Solana Track".

## GitHub

Placeholder: the public repository link is added when the repository is created.

## Demo Video

Placeholder: link to be added. Script: `docs/demo_script.md`, "Solana segment".

## On-Chain Verification

Mandato AI wallet: https://explorer.solana.com/address/52MTuW7ybqxSzcFYCZThcRVe7njjdZME5e3djvjPCcon?cluster=devnet

| What | Explorer |
|---|---|
| A: automatic 2 USDC purchase | [payment](https://explorer.solana.com/tx/2QxxBwPsXQQJNyUAK7s1RLh4SqtHTQvBbrkAa56d3yLy38c9gKjiY4wr92p48XXzVnhxXe5hN3pHEyQrQfvTTTVy?cluster=devnet), [receipt memo](https://explorer.solana.com/tx/5cQxdMhTuTYPAMVFAADWoTiuWdQUrT16o9KCYmTd1un7ZBabtYpfCxYVs5ih5M5j6g8vsHhcj5bCeQQvUTwCkJLo?cluster=devnet) |
| B: asked, then approved, 3 USDC | [payment](https://explorer.solana.com/tx/3L2tXRTKqvJf7FEdvmWxt4t73dkbSXCoFtUfC98GoHVhGrzxKXihXcu95mgwR6NoaPhoqUAmxUmgQZEYPXzhdrXS?cluster=devnet), [receipt memo](https://explorer.solana.com/tx/4pkMYynyBFy4P4NeWJTaJxkdt95yLyF8rKubyLSxFwGyBvdLJ1d9qZpk7B17T9df1CturLfQDV4NCiidr4BMajPx?cluster=devnet) |
| F: customer asked, shop refunded A | [refund](https://explorer.solana.com/tx/fGXwxBQjFopi1Qd1sUpG8N5rnmyJayMQ6GMtjcGQ4yZWDMuJX5CT8Z9jRnn9cxb7reDVknb6Vn7QaU3kbYGunB2?cluster=devnet) |
| G: two 0.01 USDC API calls | [call 1](https://explorer.solana.com/tx/jFpE3ZVXf3qgHZrgnJkP9M6BrVDijmRUeAaa99g3DPvcTvEEECSwPMc7r6sf7M6kDSs28L1tqgjoQbzUJePKEEw?cluster=devnet), [call 2](https://explorer.solana.com/tx/5JD9UkNvrhwEavYMKv7UjMGSpYvRrJPCUQjTENtWAQvmmp4zFgY4JFEZXWRoBgbcdnDLRyBaiLnKFjNr6mbTjhx3?cluster=devnet) |
| H: merchant changed the price to 1.50 USDC | [payment](https://explorer.solana.com/tx/3CyXpuwebMZmvtVUuzip9QsXpQWXFqcWqs1fnLKRNuTiDzwyXFGZjYfAUur6RoW1L7bq3uAjYC7k5qpVimMjqsys?cluster=devnet), [receipt memo](https://explorer.solana.com/tx/36j5QhUsmRfqR7bznAkqaDXgkBA9BpwzR2nLT16Xynb2EMk4D4LLVF3qra72ZodULEmA26UMfvFdf8YihZyHhk48?cluster=devnet) |
| I: merchant refunded 0.50 of it | [partial refund](https://explorer.solana.com/tx/3qwK4bT7QaUGW1VvnRfeZDZXrXN3SPXfRLM5jHQQNoMWy1CZ2AK274mbQ3SaBuoBCrLEXTPSMVXAcq4rsWB9CcG4?cluster=devnet) |
| J: reconciliation of all four shops matches | read from the chain, no new transaction |
| C, D, E (blocked, swapped address, empty wallet) | nothing to show: nothing was signed |

All checks and full signatures: `eval/reports/solana_devnet.md`, produced by `python scripts/solana_check.py`, which reads each transaction back from the public RPC. Browser screenshots with the live links: `eval/reports/solana_screens/`.

## Team

Placeholder: names and roles.
