# Plan

## Before the event (no project code!)
- [ ] Email organizers (see docs/questions_for_organizers.md)
- [ ] Assign roles: A agent+shops · B scoring+auditor · C backend+payments · D UI+README+pitch
- [ ] Everyone: run scripts/setup_mac.sh, read AP2 Checkout/Payment Mandate pages, MCP quickstart, TBC tpay + open banking docs
- [ ] Fill eval/scenarios.csv (target 200 rows, 2 labellers each)
- [ ] Fill eval/attacks_ge.csv (target ~30)
- [ ] Design 3 shop catalogs on paper (~40 products each, one malicious shop)
- [ ] Architecture diagram, screen mockups, demo script, pitch storyline

## Day 1 (Dec 5, 11:00-20:00)
- 11:00-11:30 repo + interface check
- 11:30-13:30 A: 3 MCP shops · B: hard limits + mandate model · C: FastAPI core, SQLite, receipts · D: user chat UI
- 14:00-16:30 A: shopping agent · B: signals · C: card simulator + try TBC sandbox · D: mock TBC app
- 16:30 MILESTONE 1: request -> agent -> Mandato AI -> pay (AUTO) end to end
- 17:00-19:00 A: malicious shop + re-planning · B: mandate compiler + test cases · C: decline/cancel/refund · D: dashboard feed + gauge
- 19:00 MILESTONE 2: AUTO / ASK / BLOCK all work

## Day 2 (Dec 6, 11:00-20:00)
- 11:00-13:30 A: firewall + contamination · B: auditor + reason codes · C: attention budget · D: reasons + slider
- 14:00-15:30 A: Georgian attack run · B: calibration · C: benchmark 20 tasks naive vs Mandato AI · D: counter + chart
- 15:30 FEATURE FREEZE
- 15:30-17:30 bugs, README, 2-min video
- 17:30-19:00 rehearse demo 3x, record backup video
- 19:00-20:00 push public repo, submit (confirm deadline!)
