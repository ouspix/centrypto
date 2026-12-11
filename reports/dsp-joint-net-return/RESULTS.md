# What the fixed policy earned

[Decision and answers to the economic questions](INTERPRETATION.md)

| model | scope | schedule | selected | priced | unknown | priced_USDC | account_pct |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B0 | A | original | 0 | 0 | 0 | 0.00 | 0.00 |
| B0 | A | alternate | 0 | 0 | 0 | 0.00 | 0.00 |
| B1-all | A | original | 5098 | 1035 | 34 | -1,500.61 | unknown |
| B1-all | A | alternate | 1472 | 1095 | 27 | -1,499.79 | unknown |
| B1-stronger | A | original | 2484 | 1054 | 53 | -1,504.36 | unknown |
| B1-stronger | A | alternate | 701 | 657 | 44 | -759.37 | unknown |
| F3-none-17-w0.05 | A | original | 0 | 0 | 0 | 0.00 | 0.00 |
| F3-none-17-w0.05 | A | alternate | 0 | 0 | 0 | 0.00 | 0.00 |
| F3-none-17-w0.05 | B | original | 0 | 0 | 0 | 0.00 | 0.00 |
| F3-none-17-w0.05 | B | alternate | 0 | 0 | 0 | 0.00 | 0.00 |
| B2-ridge | A | original | 0 | 0 | 0 | 0.00 | 0.00 |
| B2-ridge | A | alternate | 0 | 0 | 0 | 0.00 | 0.00 |
| B2-ridge | B | original | 74 | 68 | 6 | -46.96 | unknown |
| B2-ridge | B | alternate | 16 | 16 | 0 | 18.43 | 0.74 |
| B2-tree | A | original | 0 | 0 | 0 | 0.00 | 0.00 |
| B2-tree | A | alternate | 0 | 0 | 0 | 0.00 | 0.00 |
| B2-tree | B | original | 528 | 477 | 49 | -691.33 | unknown |
| B2-tree | B | alternate | 165 | 147 | 18 | -216.14 | unknown |

Each schedule starts with 2,500 USDC. Priced USDC is the identified subtotal along the documented zero-contribution scenario for unknown tickets. Full account return is unknown whenever an admitted execution is unresolved. The original published independent-ticket totals and the new enriched, constrained comparisons answer different questions. [Reproduced original](evidence/original-reproduction.csv) · [All accounts](evidence/accounts.csv)

## What each component contributed

The following are differences from cash and do not by themselves establish incremental value. Compare adjacent arms at the same scope and schedule. A zero for every arm can be the result of an explicit decision to stay flat. The forced-action diagnostic shows whether their economic rankings differ when they must take the best available action.

| model | orig_select | orig_priced | orig_unknown | orig_forced | alt_select | alt_priced | alt_unknown | alt_forced |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B2-ridge | 74 | -46.96 | 6 | -1,502.97 | 16 | 18.43 | 0 | -1,500.44 |
| B2-tree | 528 | -691.33 | 49 | -1,500.04 | 165 | -216.14 | 18 | -1,502.47 |
| B3-none-17-w0.05 | 0 | 0.00 | 0 | -1,502.76 | 0 | 0.00 | 0 | -1,499.94 |
| F1-none-17-w0.05 | 0 | 0.00 | 0 | -1,500.16 | 0 | 0.00 | 0 | -1,501.03 |
| F2-none-17-w0.05 | 0 | 0.00 | 0 | -1,505.63 | 0 | 0.00 | 0 | -1,500.21 |
| F3-dsp-17-w0.05 | 0 | 0.00 | 0 | -1,502.50 | 0 | 0.00 | 0 | -1,501.18 |
| F3-none-17-w0.05 | 0 | 0.00 | 0 | -1,501.53 | 0 | 0.00 | 0 | -1,504.99 |
| F3-nopeer-17-w0.05 | 0 | 0.00 | 0 | -1,501.81 | 0 | 0.00 | 0 | -1,500.86 |
| F3-rv-17-w0.05 | 0 | 0.00 | 0 | -1,503.11 | 0 | 0.00 | 0 | -1,508.03 |
| F3-size-17-w0.05 | 0 | 0.00 | 0 | -1,502.25 | 0 | 0.00 | 0 | -1,504.98 |
| F3-support-17-w0.05 | 0 | 0.00 | 0 | -1,499.83 | 0 | 0.00 | 0 | -1,526.13 |
| F3-timing-17-w0.05 | 0 | 0.00 | 0 | -1,504.38 | 0 | 0.00 | 0 | -1,503.75 |
| F4-none-17-w0.05 | 0 | 0.00 | 0 | -1,501.99 | 0 | 0.00 | 0 | -1,502.74 |
| F4-none-17-w0.2 | 0 | 0.00 | 0 | -1,502.35 | 0 | 0.00 | 0 | -1,499.59 |

The primary estimand is realized account return. F1, F2, F3 and F4 respectively isolate movement outputs, latent representations, both together, and joint movement supervision. B3 uses a fresh economic encoder. The development-selected family was F3. The seed-17 both-input export was F3-none-17-w0.05. Compare the separately measured heads and per-coin results before interpreting a small aggregate difference. [Auxiliary prediction fidelity](evidence/auxiliary-fidelity.csv) · [Payoff calibration](evidence/payoff-calibration.csv) · [Movement calibration](evidence/movement-calibration.csv)

The account score table includes per-period restarts, forced issuance, the all-candidate-identifiable clock sensitivity, zero-cost, fee-only, 1/2.5/5/10 bp adverse slippage, delayed print and candle entry. Daily blocks synchronize coins and sides. Paired intervals reflect historical calendar variability. The availability analysis retains unknown assets in the admissible set. [Seven-day paired intervals](evidence/paired-blocks.csv) · [Cohorts, contracts, width regime and periods](evidence/subgroups.csv) · [Loss mechanisms](evidence/loss-attribution.csv) · [Concentration](evidence/concentration.csv)

The path diagnostic measures the best and worst price after the feasible print, through the fixed exit, only when all components are observable. Favorable movement followed by a negative endpoint, movement before entry, insufficient excursion and costs can overlap. A cheaper or more favorable unchosen action is a hindsight ranking diagnostic. [Examples selected by chronological rules](evidence/examples.csv)
