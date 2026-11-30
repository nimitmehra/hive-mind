# Verification Report — 2026-11-30 (Morning, Day 276)
Final Verdict: **FLAG** | Claims checked: 39 | Fails remaining: 5 | Flags: 3 | Editorial tone: 8/10
Rewrites executed: 1 | Brief: `2026-11-30-morning.md`

## Editorial Assessment
Strong numeric, roll-handling, and structural execution: all explicit futures contracts (Jan Brent BZF27 $96.50, Jan WTI CLF27 $84.28, TTF Fri post-settle €84.85) avoid BZ=F/TTF=F roll distortions, US 10Y uses official Treasury par (4.94%), deployment checklist scoring is exact, and v3 scannability (6/6 Section I subheadings, 18.5w avg sentence) is clean. Five surgical provenance/wording fixes are recommended before publication, plus trimming ~15–20 words to bring total length from 1,113w into the 800–1,100w target band and glossing "backwardation" in plain English.

## Unresolved Fails
### F1. PROVENANCE_EXCLUSION_AND_FRAMING
- **Brief quote:** Japan and India brace for December rate hikes
- **Source truth:** COS Reconciliation places "SBI Research's hawkish shift to a 50 bps RBI rate hike call for Dec 2-4 MPC" in single_source_or_headline_only_excluded; plural "economists" and "India brace[s]" overstate a single institution's forecast shift.
- **Fix:** Narrow the subheading to "Japan eyes December hike as SBI calls for 50 bps in India" and change Section III "economists debate" to "SBI Research forecasts a half-point December rate hike" (or drop the single-source call per COS exclusion).
### F2. UNVERIFIED_TEMPORAL_CLAIM
- **Brief quote:** Hours earlier, the Saudi-led coalition struck Houthi targets at Yemen's Ras Isa fuel port
- **Source truth:** Both the coalition strikes at Ras Isa and Pakistan's ISPR deployment announcement occurred on Nov 29 (following a Nov 28 send-off ceremony); no staged ground-truth source establishes an "hours earlier" sequence.
- **Fix:** Replace "Hours earlier," with "On the same day," or "Separately on November 29,".
### F3. PROVENANCE_HEDGE_FIDELITY
- **Brief quote:** In Washington, Senate Republicans and Democrats are negotiating limits on offensive Iran funding ahead of a December 11 shutdown deadline.
- **Source truth:** Desk 01-diplomacy (A1) classifies the Senate funding-restriction talks as Verification: REPORTED (CNN, Jewish Insider), not CONFIRMED.
- **Fix:** Add attribution/hedging: "In Washington, Senate Republicans and Democrats are reportedly negotiating limits on offensive Iran funding ahead of a December 11 shutdown deadline."
### F4. UNVERIFIED_CAUSAL_ATTRIBUTION
- **Brief quote:** Rebounded off 93 mark on equity inflows
- **Source truth:** Staged MARKETS states "Rebounded off ₹93; pointer to 05-india" for USD/INR and attributes India's equity bounce to easing front-month oil and regional tech carry-over; FII/equity-inflow attribution is absent from the staged packet (and USD/INR at 92.59 is +0.15% vs Friday's 92.45 INR=X close).
- **Fix:** Change Section II USD/INR driver to "Rebounded off ₹93 early weakness" and Section III New Delhi tone to "Equities rebound with regional tech".
### F5. UNVERIFIED_DESCRIPTOR
- **Brief quote:** Friday's seizure of a mid-sized US bank.
- **Source truth:** Staged MARKETS references "United Fidelity Bank seizure" without specifying asset tier or "mid-sized" classification.
- **Fix:** Replace "a mid-sized US bank" with "a US bank (United Fidelity Bank)" or "United Fidelity Bank".

## Minor Flags
1. Word count is 1,113w — 13 words above the 800–1,100w target (well within the 1,300w hard cap).
2. Jargon check: "$4.44 Jan–Feb backwardation" in Section III (Energy & Shipping) is not explained simply on first use; gloss as "near-term futures trading $4.44 above February contracts".
3. Section II European Gas (TTF) lists "Holds above €80 on Gulf LNG risk" and "Mostly" war-driven; MARKETS confirms €4.85 above the €80 trigger but does not list "Gulf LNG risk" or a numeric war-share percentage for TTF.
