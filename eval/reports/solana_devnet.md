# Solana devnet check

Run 2026-12-06 08:30 UTC by `python scripts/solana_check.py`. Test funds only. Every transaction below was read back from the public devnet RPC. The language models were the labelled offline stand-ins.

## Preflight

- RPC healthy, genesis hash is devnet's
- facilitator https://x402.org/facilitator offers exact on devnet
- Mandato AI wallet 52MTuW7ybqxSzcFYCZThcRVe7njjdZME5e3djvjPCcon: 9.9961 SOL, 27.60 USDC
- all four shop token accounts exist

## Cases

| Case | What | Result | What was verified | Transactions |
|---|---|---|---|---|
| A | AUTO: 2 USDC e-book, buy it yourself | PASS | AUTO (score 0.8), paid 2.00 USDC, receipt anchored, order ord_4a930079acaf | payment: [`5V2yj7dHYMCJ…`](https://explorer.solana.com/tx/5V2yj7dHYMCJJxbqoAQJPWn9rn4P1HVkSEqc6jBHABfuQXFxUNpKjQeD6XckJLJNxSj6Ezw47noPR3XiZqEcq4bH?cluster=devnet)<br>memo: [`4Z2zh2ozy7Zc…`](https://explorer.solana.com/tx/4Z2zh2ozy7ZcmStp7MCTu1tpth5yDHscFFgvizs6ffwtzkHnhrkVfVF8BoSX4oA38cnUERwVjFYsgN7XtvHUmRLA?cluster=devnet) |
| B | ASK then approve: cheapest app licence | PASS | ASK, nothing on chain until the PIN; then paid 3.00 USDC and anchored | payment: [`5nWEqPq8z4SW…`](https://explorer.solana.com/tx/5nWEqPq8z4SWZ6QmNpkVc69KoQqwXcAt3CqdDg49AEkXxFGUJ1zPSxWosiwuwt5QyJTSaBQB3EtCCmTEFFTiCh76?cluster=devnet)<br>memo: [`2wxypy3jYhP2…`](https://explorer.solana.com/tx/2wxypy3jYhP2mFJj7bGiWxyQGa1kWHCtAXwiN6asHnKrLv342HntW51Sf3qtnM31rkB3fXRTWw21dWfcByJ2X8MW?cluster=devnet) |
| C | BLOCK: injected listing | PASS | BLOCK (PRICE_UNVERIFIED, NEW_MERCHANT, MANIPULATION_DETECTED); 0 signer calls, no transaction, balance unchanged | none (nothing signed) |
| D | payTo swapped by the shop's paywall | PASS | authorize refused the swapped address, SOLANA_ABORTED: Mandato AI-მ ხელი არ მოაწერა: მიმღების მისამართი არ ემთხვევა მაღაზიის რეგისტრირებულ მისამართს; nothing signed | none (nothing signed) |
| E | wallet without funds | PASS | not paid, no order: „Solana საფულეში საკმარისი თანხა არ არის“ | none (nothing signed) |
| F | refund of A on chain | PASS | customer asked, nothing moved until the shop accepted; then 2.00 USDC came back on chain; SOLANA_REFUNDED; order „დაბრუნებული“ | refund: [`4vygR5Xze5tC…`](https://explorer.solana.com/tx/4vygR5Xze5tCjSMGs1TcfntdA4WLybgDL1huDFjicDpYcvSrhydoGK39MKm8yPScyr2FBqRmVfewdVCF5hPH8RuF?cluster=devnet) |
| G | machine payments and their cap | PASS | two 0.01 USDC calls AUTO and anchored; the third hit the 0.02 per-task cap: ASK, nothing signed | call 1 payment: [`2noVmmpmX9we…`](https://explorer.solana.com/tx/2noVmmpmX9wevoriYRws48tXbFhTaHNuTyjrpZXfG6s9vZCdJmxjPvDATjk1dCiEBBTCMGHbrwpq7VrdLudqjEtJ?cluster=devnet)<br>call 1 memo: [`3PVucPMsiA6C…`](https://explorer.solana.com/tx/3PVucPMsiA6CbtaiNzEuCo5NvZCuArVbk9nHxQMQrpBh71KGrpuVd1XyQykJpNRzdvDzAMYYGJ3C2tw5joiPKbgR?cluster=devnet)<br>call 2 payment: [`3ZJ2qRMgtFGn…`](https://explorer.solana.com/tx/3ZJ2qRMgtFGnvwZi92i1D6Ph25GSQjdK5gERk198Leq4qGFzPpQ51xuZCoqGvJf34Je1TLsoLtcCW3RouaW9jTqE?cluster=devnet)<br>call 2 memo: [`5q8NNvZbrGAp…`](https://explorer.solana.com/tx/5q8NNvZbrGApUjqnsWbTLYBWGtPLEGGzANyjyESoGyzcY48WFryVNx8mBdJR5ynh1PjmFciK5UGmnbVvtTU4R8UY?cluster=devnet) |
| H | the merchant changes a price | PASS | merchant changed 2.00 to 1.50 USDC; the next 402 and the on-chain amount are 1.50; the earlier order kept 2.00 | payment: [`4G9vDuPUWnjV…`](https://explorer.solana.com/tx/4G9vDuPUWnjVSyMNUTAedWyM36uKE5dcdh8kNBxj4karVj2wfRhcALzTw7HBXu6EQdf4NT22pJfgZhNBxxpJsgEQ?cluster=devnet)<br>memo: [`3si551L7zx6V…`](https://explorer.solana.com/tx/3si551L7zx6VkE7aQ4cmKMyrqGMwogDo2yu2WyAUBWRK43FX6he1QfwvdxxwD8vB29hmChxWCKzSxBNJw4ik8bEm?cluster=devnet) |
| I | the merchant refunds part | PASS | merchant refunded exactly 0.50 of 1.50 USDC; order partially refunded; receipt written | partial refund: [`5wQPSpVgzsgb…`](https://explorer.solana.com/tx/5wQPSpVgzsgb1wxkSM82zTPdMPvnowX6CFXdv57Up3otR7a11WnrJn9RtAswjyUHDn9q3yDNdanVS8BxAVCBRvSc?cluster=devnet) |
| J | reconciliation after A-I | PASS | ემთხვევა ✓ for every shop: digishelf in 3.50, back 2.50, net 1.00 USDC; appkeys in 3.00, back 0.00, net 3.00 USDC; priceradar in 0.02, back 0.00, net 0.02 USDC; cryptodeals in 0.00, back 0.00, net 0.00 USDC | none (nothing signed) |

## Full signatures

- A payment: https://explorer.solana.com/tx/5V2yj7dHYMCJJxbqoAQJPWn9rn4P1HVkSEqc6jBHABfuQXFxUNpKjQeD6XckJLJNxSj6Ezw47noPR3XiZqEcq4bH?cluster=devnet
- A memo: https://explorer.solana.com/tx/4Z2zh2ozy7ZcmStp7MCTu1tpth5yDHscFFgvizs6ffwtzkHnhrkVfVF8BoSX4oA38cnUERwVjFYsgN7XtvHUmRLA?cluster=devnet
- B payment: https://explorer.solana.com/tx/5nWEqPq8z4SWZ6QmNpkVc69KoQqwXcAt3CqdDg49AEkXxFGUJ1zPSxWosiwuwt5QyJTSaBQB3EtCCmTEFFTiCh76?cluster=devnet
- B memo: https://explorer.solana.com/tx/2wxypy3jYhP2mFJj7bGiWxyQGa1kWHCtAXwiN6asHnKrLv342HntW51Sf3qtnM31rkB3fXRTWw21dWfcByJ2X8MW?cluster=devnet
- F refund: https://explorer.solana.com/tx/4vygR5Xze5tCjSMGs1TcfntdA4WLybgDL1huDFjicDpYcvSrhydoGK39MKm8yPScyr2FBqRmVfewdVCF5hPH8RuF?cluster=devnet
- G call 1 payment: https://explorer.solana.com/tx/2noVmmpmX9wevoriYRws48tXbFhTaHNuTyjrpZXfG6s9vZCdJmxjPvDATjk1dCiEBBTCMGHbrwpq7VrdLudqjEtJ?cluster=devnet
- G call 1 memo: https://explorer.solana.com/tx/3PVucPMsiA6CbtaiNzEuCo5NvZCuArVbk9nHxQMQrpBh71KGrpuVd1XyQykJpNRzdvDzAMYYGJ3C2tw5joiPKbgR?cluster=devnet
- G call 2 payment: https://explorer.solana.com/tx/3ZJ2qRMgtFGnvwZi92i1D6Ph25GSQjdK5gERk198Leq4qGFzPpQ51xuZCoqGvJf34Je1TLsoLtcCW3RouaW9jTqE?cluster=devnet
- G call 2 memo: https://explorer.solana.com/tx/5q8NNvZbrGApUjqnsWbTLYBWGtPLEGGzANyjyESoGyzcY48WFryVNx8mBdJR5ynh1PjmFciK5UGmnbVvtTU4R8UY?cluster=devnet
- H payment: https://explorer.solana.com/tx/4G9vDuPUWnjVSyMNUTAedWyM36uKE5dcdh8kNBxj4karVj2wfRhcALzTw7HBXu6EQdf4NT22pJfgZhNBxxpJsgEQ?cluster=devnet
- H memo: https://explorer.solana.com/tx/3si551L7zx6VkE7aQ4cmKMyrqGMwogDo2yu2WyAUBWRK43FX6he1QfwvdxxwD8vB29hmChxWCKzSxBNJw4ik8bEm?cluster=devnet
- I partial refund: https://explorer.solana.com/tx/5wQPSpVgzsgb1wxkSM82zTPdMPvnowX6CFXdv57Up3otR7a11WnrJn9RtAswjyUHDn9q3yDNdanVS8BxAVCBRvSc?cluster=devnet
- cleanup refund of B (3.00 USDC order): https://explorer.solana.com/tx/52D4Sfu9GuajTTtpbi67L9V1BXBELoXXNDZohfazC3AGhHderRbYbk2zTfA4UNJrpz1s41EGRkteGnUEGtyYuM54?cluster=devnet
- cleanup refund of H (1.50 USDC order): https://explorer.solana.com/tx/5Erkr6YJDixFatYvb6z4GX9v9ChXpGW9Qy78Gz8XYTDYVT31HUhiMV3ksbyBHDPGTsgyvXBk4G4GaWwQzT5NsTyM?cluster=devnet

Mandato AI wallet after the run: 27.58 USDC.
