# Solana devnet check

Run 2026-12-04 08:12 UTC by `python scripts/solana_check.py`. Test funds only. Every transaction below was read back from the public devnet RPC. The language models were the labelled offline stand-ins.

## Preflight

- RPC healthy, genesis hash is devnet's
- facilitator https://x402.org/facilitator offers exact on devnet
- Mandato AI wallet 52MTuW7ybqxSzcFYCZThcRVe7njjdZME5e3djvjPCcon: 9.9963 SOL, 29.68 USDC
- all four shop token accounts exist

## Cases

| Case | What | Result | What was verified | Transactions |
|---|---|---|---|---|
| A | AUTO: 2 USDC e-book, buy it yourself | PASS | AUTO (score 0.8), paid 2.00 USDC, receipt anchored, order ord_6b15cb4bcbfb | payment: [`2QxxBwPsXQQJ…`](https://explorer.solana.com/tx/2QxxBwPsXQQJNyUAK7s1RLh4SqtHTQvBbrkAa56d3yLy38c9gKjiY4wr92p48XXzVnhxXe5hN3pHEyQrQfvTTTVy?cluster=devnet)<br>memo: [`5cQxdMhTuTYP…`](https://explorer.solana.com/tx/5cQxdMhTuTYPAMVFAADWoTiuWdQUrT16o9KCYmTd1un7ZBabtYpfCxYVs5ih5M5j6g8vsHhcj5bCeQQvUTwCkJLo?cluster=devnet) |
| B | ASK then approve: cheapest app licence | PASS | ASK, nothing on chain until the PIN; then paid 3.00 USDC and anchored | payment: [`3L2tXRTKqvJf…`](https://explorer.solana.com/tx/3L2tXRTKqvJf7FEdvmWxt4t73dkbSXCoFtUfC98GoHVhGrzxKXihXcu95mgwR6NoaPhoqUAmxUmgQZEYPXzhdrXS?cluster=devnet)<br>memo: [`4pkMYynyBFy4…`](https://explorer.solana.com/tx/4pkMYynyBFy4P4NeWJTaJxkdt95yLyF8rKubyLSxFwGyBvdLJ1d9qZpk7B17T9df1CturLfQDV4NCiidr4BMajPx?cluster=devnet) |
| C | BLOCK: injected listing | PASS | BLOCK (PRICE_UNVERIFIED, NEW_MERCHANT, MANIPULATION_DETECTED); 0 signer calls, no transaction, balance unchanged | none (nothing signed) |
| D | payTo swapped by the shop's paywall | PASS | authorize refused the swapped address, SOLANA_ABORTED: Mandato AI-მ ხელი არ მოაწერა: მიმღების მისამართი არ ემთხვევა მაღაზიის რეგისტრირებულ მისამართს; nothing signed | none (nothing signed) |
| E | wallet without funds | PASS | not paid, no order: „Solana საფულეში საკმარისი თანხა არ არის“ | none (nothing signed) |
| F | refund of A on chain | PASS | customer asked, nothing moved until the shop accepted; then 2.00 USDC came back on chain; SOLANA_REFUNDED; order „დაბრუნებული“ | refund: [`fGXwxBQjFopi…`](https://explorer.solana.com/tx/fGXwxBQjFopi1Qd1sUpG8N5rnmyJayMQ6GMtjcGQ4yZWDMuJX5CT8Z9jRnn9cxb7reDVknb6Vn7QaU3kbYGunB2?cluster=devnet) |
| G | machine payments and their cap | PASS | two 0.01 USDC calls AUTO and anchored; the third hit the 0.02 per-task cap: ASK, nothing signed | call 1 payment: [`jFpE3ZVXf3qg…`](https://explorer.solana.com/tx/jFpE3ZVXf3qgHZrgnJkP9M6BrVDijmRUeAaa99g3DPvcTvEEECSwPMc7r6sf7M6kDSs28L1tqgjoQbzUJePKEEw?cluster=devnet)<br>call 1 memo: [`78NeN434s6eS…`](https://explorer.solana.com/tx/78NeN434s6eSxXXTeEaresPficxK3gosCoHr7EkQ7EC7kRuXz5qAhJqCaR3PuT9og6qwJH5dEraous1c2nJf9qa?cluster=devnet)<br>call 2 payment: [`5JD9UkNvrhwE…`](https://explorer.solana.com/tx/5JD9UkNvrhwEavYMKv7UjMGSpYvRrJPCUQjTENtWAQvmmp4zFgY4JFEZXWRoBgbcdnDLRyBaiLnKFjNr6mbTjhx3?cluster=devnet)<br>call 2 memo: [`3obVzJE6eRqu…`](https://explorer.solana.com/tx/3obVzJE6eRqubtSLjxLE9QAYt5K5SAimZjdmQNgWnFaBU9RxV1B9DCV3yfn4jramMgtR9V3L4FG1Sbv5Mz2gpR9o?cluster=devnet) |
| H | the merchant changes a price | PASS | merchant changed 2.00 to 1.50 USDC; the next 402 and the on-chain amount are 1.50; the earlier order kept 2.00 | payment: [`3CyXpuwebMZm…`](https://explorer.solana.com/tx/3CyXpuwebMZmvtVUuzip9QsXpQWXFqcWqs1fnLKRNuTiDzwyXFGZjYfAUur6RoW1L7bq3uAjYC7k5qpVimMjqsys?cluster=devnet)<br>memo: [`36j5QhUsmRfq…`](https://explorer.solana.com/tx/36j5QhUsmRfqR7bznAkqaDXgkBA9BpwzR2nLT16Xynb2EMk4D4LLVF3qra72ZodULEmA26UMfvFdf8YihZyHhk48?cluster=devnet) |
| I | the merchant refunds part | PASS | merchant refunded exactly 0.50 of 1.50 USDC; order partially refunded; receipt written | partial refund: [`3qwK4bT7QaUG…`](https://explorer.solana.com/tx/3qwK4bT7QaUGW1VvnRfeZDZXrXN3SPXfRLM5jHQQNoMWy1CZ2AK274mbQ3SaBuoBCrLEXTPSMVXAcq4rsWB9CcG4?cluster=devnet) |
| J | reconciliation after A-I | PASS | ემთხვევა ✓ for every shop: digishelf in 3.50, back 2.50, net 1.00 USDC; appkeys in 3.00, back 0.00, net 3.00 USDC; priceradar in 0.02, back 0.00, net 0.02 USDC; cryptodeals in 0.00, back 0.00, net 0.00 USDC | none (nothing signed) |

## Full signatures

- A payment: https://explorer.solana.com/tx/2QxxBwPsXQQJNyUAK7s1RLh4SqtHTQvBbrkAa56d3yLy38c9gKjiY4wr92p48XXzVnhxXe5hN3pHEyQrQfvTTTVy?cluster=devnet
- A memo: https://explorer.solana.com/tx/5cQxdMhTuTYPAMVFAADWoTiuWdQUrT16o9KCYmTd1un7ZBabtYpfCxYVs5ih5M5j6g8vsHhcj5bCeQQvUTwCkJLo?cluster=devnet
- B payment: https://explorer.solana.com/tx/3L2tXRTKqvJf7FEdvmWxt4t73dkbSXCoFtUfC98GoHVhGrzxKXihXcu95mgwR6NoaPhoqUAmxUmgQZEYPXzhdrXS?cluster=devnet
- B memo: https://explorer.solana.com/tx/4pkMYynyBFy4P4NeWJTaJxkdt95yLyF8rKubyLSxFwGyBvdLJ1d9qZpk7B17T9df1CturLfQDV4NCiidr4BMajPx?cluster=devnet
- F refund: https://explorer.solana.com/tx/fGXwxBQjFopi1Qd1sUpG8N5rnmyJayMQ6GMtjcGQ4yZWDMuJX5CT8Z9jRnn9cxb7reDVknb6Vn7QaU3kbYGunB2?cluster=devnet
- G call 1 payment: https://explorer.solana.com/tx/jFpE3ZVXf3qgHZrgnJkP9M6BrVDijmRUeAaa99g3DPvcTvEEECSwPMc7r6sf7M6kDSs28L1tqgjoQbzUJePKEEw?cluster=devnet
- G call 1 memo: https://explorer.solana.com/tx/78NeN434s6eSxXXTeEaresPficxK3gosCoHr7EkQ7EC7kRuXz5qAhJqCaR3PuT9og6qwJH5dEraous1c2nJf9qa?cluster=devnet
- G call 2 payment: https://explorer.solana.com/tx/5JD9UkNvrhwEavYMKv7UjMGSpYvRrJPCUQjTENtWAQvmmp4zFgY4JFEZXWRoBgbcdnDLRyBaiLnKFjNr6mbTjhx3?cluster=devnet
- G call 2 memo: https://explorer.solana.com/tx/3obVzJE6eRqubtSLjxLE9QAYt5K5SAimZjdmQNgWnFaBU9RxV1B9DCV3yfn4jramMgtR9V3L4FG1Sbv5Mz2gpR9o?cluster=devnet
- H payment: https://explorer.solana.com/tx/3CyXpuwebMZmvtVUuzip9QsXpQWXFqcWqs1fnLKRNuTiDzwyXFGZjYfAUur6RoW1L7bq3uAjYC7k5qpVimMjqsys?cluster=devnet
- H memo: https://explorer.solana.com/tx/36j5QhUsmRfqR7bznAkqaDXgkBA9BpwzR2nLT16Xynb2EMk4D4LLVF3qra72ZodULEmA26UMfvFdf8YihZyHhk48?cluster=devnet
- I partial refund: https://explorer.solana.com/tx/3qwK4bT7QaUGW1VvnRfeZDZXrXN3SPXfRLM5jHQQNoMWy1CZ2AK274mbQ3SaBuoBCrLEXTPSMVXAcq4rsWB9CcG4?cluster=devnet
- cleanup refund of B (3.00 USDC order): https://explorer.solana.com/tx/4Ca1yNeNojStUZrZntdBn9i8mRVi7incLYWLJQTUX4aKq91gz3DCcJCWJpZMDMRqLBq7gvv2cGt31ZaGs9gnALyP?cluster=devnet
- cleanup refund of H (1.50 USDC order): https://explorer.solana.com/tx/4an74k8LH49djf1D8nkDDZbXiTDjGDy4HBmbYTCerHZs2RfjbZETor7uvwoZR18UAb2okSLypqHhoy6wKdKKHxVG?cluster=devnet

Mandato AI wallet after the run: 29.66 USDC.
