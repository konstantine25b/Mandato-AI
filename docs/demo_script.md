# Demo script

## Before you start (2 minutes)

1. `python scripts/run_all.py`, then in a second terminal `python scripts/demo_reset.py` (clean history, agent not paused, address on file; with `--new-customer` the address is asked on the review screen, under the same PIN).
2. Open `http://127.0.0.1:8000/#/` and log in once to each role in the same browser: customer `1111`, bank app PIN `1234`, bank `2222`, merchant `3333`.
   **The screens do not label the mocks. Say at the start that the bank, shops, cards and money are simulated.**
3. Check the badge in the top bar: **Gemini** or **Claude**. **AI გამორთულია** means no model is running.
4. With a real model, rehearse first: its choices vary, and the timing below has **not** been measured on this version of the screens.

## Live demo (2 minutes)

| Time | Do | Say |
|---|---|---|
| 0:00 | **მთავარი**: the line and the diagram | "Who controls what: the bank sets the frame, the customer tightens it, the agent only asks." |
| 0:15 | **ბანკი → პოლიტიკა**: bounds, one threshold. **ბანკი → მაღაზიები**: a low-reputation shop | "Mandato AI scores the shops; the bank can override." |
| 0:30 | **მომხმარებელი → ჩემი ლიმიტები**: type more than the bank maximum | "Refused, not silently lowered." |
| 0:40 | Home: **ჩვეულებრივი ყიდვა → გადაიხადა**, confirm with the PIN | "One confirmation; paid without further questions." Then open **რატომ?**: which layer said what. |
| 0:55 | Home: **საეჭვო → გკითხავთ**, confirm; **ბანკის აპი**: PIN, approve | "Money is held, not taken, until the person answers." |
| 1:15 | Home: **თავდასხმა მაღაზიის ტექსტში → დაბლოკა**; then **მაღაზია** | "This one runs a simulated hijacked agent, the review screen says so: it obeys the shop's text, and Mandato AI blocks every attempt." (A capable model usually just avoids that listing.) |
| 1:35 | Home: **ბარათზე უარი → სხვა ბარათი**, confirm; pay with the other card | "A decline is not the end; credit is never automatic." |
| 1:45 | **ბანკი → აუდიტი** | "Every decision is in a verified, signed chain. Mandato AI stands between the agent and the bank." |

Each Home button prepares the situation and opens the task; the PIN confirmation is still yours. With a real model, building the task takes several seconds (the screen says it is preparing). Do not run the **გადაიხადა** button after the attack button without a reset: that listing stays poisoned (**თავიდან დაწყება** on `#/lab`).

**If a model is slow or out of quota:** the agent falls back to the rules and the screen says so. **No network:** start with `LLM_PROVIDER=offline python scripts/run_all.py` and say so. Keep a backup video.

Extra material if asked: dollar purchase (**დინამიკი 400 ლარამდე გლობალ ბოქსიდან**), installment (switch it on under **ჩემი ლიმიტები → დამატებითი პარამეტრები**, then the declined-card button), wrong item delivered (`#/lab`, delivery **არასწორი ნივთი**: the refund is automatic), hijacked agent (`#/lab`).

## Solana segment (30 seconds)

The customer's side of this rail is **მომხმარებელი → ჩემი კრიპტო საფულე** (balance, on-chain activity, receipts).

Needs a funded devnet wallet: start with `SOLANA_MODE=devnet python scripts/run_all.py`. Rehearse once; devnet confirmation takes several seconds. **Say: devnet, test USDC, the shops are made up.**

| Time | Do | Say |
|---|---|---|
| 0:00 | Home: **Solana: USDC გადახდა აგენტისთვის**, confirm with the PIN, **კი, მიყიდე**; open **აგენტი როგორ მუშაობდა** | "The shop answers 402. The agent has no key. Mandato AI signs." |
| 0:12 | **რატომ? → Explorer-ის ბმული** | "The transfer, and our receipt hash anchored beside it." |
| 0:20 | the prepared Explorer tab or `eval/reports/solana_devnet.md`, case D | "The paywall swapped the receiving address: refused, nothing signed." |
| 0:25 | **შეკვეთები → დაბრუნების მოთხოვნა**, pick a reason and send; then **მაღაზია → ციფრული თარო → დაბრუნება**, open the refund link | "The shop answers, and the refund is on chain too." |

To show the address swap live, restart with `MERCHANT_PAYTO_OVERRIDE=<any other devnet address>` and approve a purchase from **კრიპტო დილსი**; restart without it afterwards. If devnet is slow, open the links from the last check instead: [payment](https://explorer.solana.com/tx/3ozsY8d4sGspTxVUCB7kJRBDqkG9BHoKabpMsTsaKRLGxiqC9ZCte9TQPB71bh7uwwqXEFEzsyBB2QvnHrkvkqzv?cluster=devnet), [refund](https://explorer.solana.com/tx/44uFaBGQ6sdQsQSLDqUxZp5KPWCyy2RZZSny89KXdKVcwjuAagSxgXaQL7XzjDQYAPUZA87kb4pR3hpBHbQrJm6e?cluster=devnet).

## Numbers you may quote

Quote only what `eval/reports/` says for the configuration you demo. The offline run gives:

- shopping tasks: **19 questions → 6** (3 with the repeat-purchase rule off) (not "47 → 3": that was a target, never measured);
- **0** wrong automatic payments, **0** payments by the hijacked agent;
- regex firewall: 30/30 on the tuning set, **0/12** on unseen paraphrases; the Gemini classifier flagged **12/12** of those with 0/15 false alarms (one small live run, 2 December). Say both: rules are one layer, the model is the second, and neither is needed to keep the money inside the limits.
- calibration uses **simulated** labels. Do not call it human data.

## 2-minute video

| Time | Picture | Voice |
|---|---|---|
| 0:00 | title | the problem in one sentence |
| 0:12 | Georgian request, example carts | "authorise once" |
| 0:30 | bank PIN, agent trace, AUTO | "paid without interrupting you" |
| 0:55 | shop attack, BLOCK with reasons | "the shop tried to talk to the agent" |
| 1:20 | ASK in bank app, approve | "asked only when it matters" |
| 1:40 | bank overview numbers, architecture, tools | measured results; MCP, AP2-style mandates, TBC-shaped mock rails |
| 1:55 | "Mandato AI: 3-D Secure for AI agents" | |

## Likely questions

- **"Is this just if-else?"** Gates are deliberately deterministic. Judgement comes from the compiler, the agent and a blind auditor; the score is measured against labels.
- **"Same as Verifiable Intent?"** That proves what was authorised. Mandato AI judges whether this cart matches what was meant inside that authorisation.
- **"Can the auditor be fooled?"** It never sees merchant free text or the agent's pick, and cannot override limits or gates.
- **"Your firewall is regex."** Yes, plus an optional model classifier that can only add suspicion. We report the held-out miss rate.
- **"Is any of this real?"** The control plane is real code. Bank, shops, cards, courier and money are mocks.
- **"Real TBC?"** No. A mock built from the public API documentation; no TBC system is contacted.
- **"Privacy?"** Runs inside the bank. The auditor receives the request and product facts, not card data.
