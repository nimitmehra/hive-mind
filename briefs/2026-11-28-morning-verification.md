# Verification Report — 2026-11-28 (Morning, Day 274)
Final Verdict: **PASS** | Claims checked: 18 | Fails remaining: 0 | Flags: 3 | Editorial tone: 9/10
Rewrites executed: 0 | Brief: `2026-11-28-morning.md`

## Editorial Assessment
Strong v2 Economist-style brief (~1,570 words, within the 1,650-word cap) with zero inline provenance brackets, zero pipeline jargon, no stacked sub-bullets in Section I, and no fabricated quotation marks. All staged numerical series (explicit Jan Brent/WTI contracts, Dec Gold, official Treasury 10Y par yield at 4.94% vs Nov 25 4.85%, FRED HY OAS at 3.77% vs Nov 24 3.72%, indices, VIX, and USD/INR) match the ground-truth packet without contract-roll distortions (NG=F, ^IRX, and continuous precious-metals rolls were properly avoided). Major contested items (Ras Tanura damage, Gofman-Zamir rift, US OPEC-exit pressure, and IRGC mine claims) are cleanly hedged. Two minor precision notes (unhedged Senate Democrats CR line in the Section III Region table; omission of 'Met' and the 3.75% OAS trigger note in Deployment Checklist leg 2) and truncation of Research Desks/lower Markets & Changelog inputs are documented in flags.

## Minor Flags
1. Section III Region table (United States) states 'Senate Democrats finalized a December 11 funding-bill war-powers cap' without a 'reportedly' hedge, whereas Graph Changelog classifies that legislative item as REPORTED.
2. Section IV Deployment Checklist scores leg 2 ('US 10Y below 5.00% & credit not widening') as 'Narrowing margin' without explicitly echoing Reconciliation's 'Met (narrowing margin)' label or noting that the 3.77% HY OAS print crossed the 3.75% trigger (recorded as FIRED in Graph Changelog).
3. Audit scope caveat: several secondary figures and catalysts (15% US allied tariff caps, ECB succession clarity, STOXX 600 +1.08%, Nifty IT -1.88%, FII 19th straight buying session, and Section II war-attribution percentages) could not be directly verified because Research Desks and the lower portions of Markets and Graph Changelog were truncated/omitted from the staged prompt inputs.
