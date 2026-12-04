# Centrypto desk validation

**Keep the numerical multiscale features for native-hour risk research, retain the frozen reference as fallback, and leave the full-calendar replacement decision unresolved.** The causal alert comparison remains **unresolved**. Close the tested 15-minute formulation for **directional calls** while retaining its small probability-score result. The studies are retrospective and use the original cutoff and frozen historical vintages. [Sealed protocol](PROTOCOL.md) · [Preceding native audit](../dsp-native-audit/README.md)

## 1. What produced the +0.061064 bp gain

All four models face the same 555,636 native hours. The old A fit was deterministically reconstructed and its archived quantiles matched on every original key. The only two added fitted controls use A's identical training keys, weights, volatility scaling, stride and tree parameters.

| Forecast change | Gain in mean p50/p80/p95 pinball | Synchronized seven-day interval |
| --- | ---: | ---: |
| Frozen reference → core refit on A's rows | −0.006752 bp | −0.013623 to +0.000669 |
| Core refit → add validity flags | −0.000240 bp | −0.000569 to +0.000012 |
| Validity flags → add numerical energy and envelope summaries (A) | **+0.068056 bp** | **+0.054687 to +0.080134** |
| Frozen reference → A | **+0.061064 bp** | **+0.045011 to +0.076606** |

The numerical features account for the gain. The training cohort and additional validity bits do not explain it. With A on its support and the frozen tree elsewhere, **all 620,568 observed hours** are scored, including 64,932 fallback outcomes. Loss moves from **8.96478 to 8.91108 bp**. Native empirical p50/p80/p95 coverage moves from **50.23/80.78/95.45%** to **49.92/80.23/95.19%**. The average p95–p50 width contracts from 69.95 to 68.10 bp. The high-volatility group gains **+0.16078 bp** on 148,127 observed hours.

There are **790,781 mature forecasts** under the fixed rule, of which 600,619 meet A's predecision support. The combined forecast's full-calendar native bound is **−0.07611 to +0.10171 bp** using observed return floors. The prespecified high-volatility group has a positive bound of **+0.00690 to +0.18534 bp**. On a fallback row the difference is exactly zero for every possible realized volatility. The native high-volatility result and observed calibration support keeping the numerical summaries in the research benchmark. The full-calendar result leaves blanket replacement unresolved. [Attribution and all folds](evidence/multiscale-comparisons.csv) · [Calendar intervals](evidence/multiscale-blocks.csv) · [Coverage and bounds](evidence/multiscale-coverage-bounds.csv) · [Calibration](evidence/multiscale-calibration.csv)

## 2. One causal alert budget

Each arm gets at most one alert per common five-minute timestamp, choosing its highest eligible score. Each threshold was frozen to **858 of 8,586 April timestamps** using that arm's calibration and the same burden rule. Evaluation contains 52,433 scheduled mature slots over 184 UTC dates. Ranking and the threshold use only information at or before that slot. The existing independent-threshold and retrospective equal-count decisions remain archived.

| Actual decision clock | Calibrated incumbent | Timing model |
| --- | ---: | ---: |
| Issued alerts | 6,201 | 9,794 |
| Verified catches with at least 60 seconds of lead | 1,946 | 3,287 |
| Verified catches per 100 issued | 31.38 | 33.56 |
| Verified false alerts per day, including late touches | 15.39 | 22.28 |
| Definite late alerts | 1,335 | 2,052 |
| Unknown lead outcome | 1,423 | 2,408 |
| Verified catches with another minute of delay | 1,053 | 1,788 |

The timing arm issued **3,593 more alerts** and recorded **1,341 more verified catches**. The paired native bounds are **−16 to +3,683 catches** at the actual clock and **−205 to +2,259** with one additional minute of delay. The resulting catch-rate ranges are 31.38–54.33 and 33.56–58.15 per 100 issued alerts. They overlap. The additional workload and the verified catches are measurable. A larger realized number of catches after resolving unknown prices remains undecided. There are 2,373 multi-asset episodes among the 4,377 episodes in the capacity union. The ten largest episodes account for 1.95% and 2.13% of each arm's verified catches. [Per-contract and window results](evidence/alert-capacity-results.csv) · [Paired bounds](evidence/alert-catch-bounds.csv) · [Episode concentration and calendar intervals](evidence/alert-episode-summary.csv)

The decision is **one second after the five-minute origin**. A first touch at the start of minute two can be only 59 seconds later. Without an exact trade clock, minute three through five can establish a full minute of lead if the earlier path excludes a touch. The one-minute delay shifts the disputed boundary to minute three. This accounting preserves absence of an exact trade clock, missing minute prices, aggregates that constrain existence but not timing, and source conflicts. Verified, full archived trade windows supplied exact timestamps where they intersected the selected alerts. [April thresholds](evidence/capacity-calibration.csv) · [Trade receipts](evidence/alert-trade-sources.csv) · [Original minute rule and actual clock](evidence/alert-minute-versus-clock.csv)

### What the disputed legacy alerts resolve

The audit reproduced the **1,985 incumbent-only and 878 timing-only originally unknown alerts**. For 60 seconds of actual lead, new evidence resolves **223 catches and 403 no-catches** for the incumbent and **82 catches and 183 no-catches** for timing. The remaining disputed unknowns are 1,359 and 613 respectively. Common decisions cancel. On the original minute-bin outcome alone, the refined paired bound narrows from **−616 to +2,247** to **−38 to +1,528**. On actual 60-second lead, the tighter clock introduces additional ambiguity in previously labeled minutes. The matched-burden bound becomes **−12,526 to +13,803**. These are identification bounds under different definitions, separate from calendar resampling. [Disputed alerts by stage and delay](evidence/legacy-disputed-resolution.csv)

## 3. Fifteen-minute signed direction

The frozen tree's median sign was calibrated using earlier out-of-fit native endpoint predictions. Both arms used the same earlier-only smoothed instrument priors. The first calibration month uses April out-of-fit scores from the frozen May checkpoint. The 766,696 native endpoint returns included **8,288 flats**, which remain visible and are excluded from binary scoring. Among 758,408 nonflat returns, 375,621 went up and 382,787 went down. Equal-day up frequency was **49.54%**.

| Comparator | Brier loss | Equal-day hit rate |
| --- | ---: | ---: |
| Calibrated instrument prior | 0.25000338 | 50.35% |
| Same prior plus frozen median sign | 0.24997034 | 50.49% |

The Brier gain is **+0.00003304**, with seven-day interval **+0.00000585 to +0.00006117**. The hit-rate gain is **+0.137 percentage points**, with interval **−0.033 to +0.294**. The augmented arm's correct calls averaged **34.67 bp** of absolute return and incorrect calls **35.56 bp**. This supports a very small historical probability increment and leaves a hit-rate advantage unresolved. Close the tested formulation for direction calls. The existing 15-minute median and three-quantile scores and the 60/240-minute models stay frozen. [Results by month and cohort](evidence/sign15-results.csv) · [Calibration bins](evidence/sign15-calibration.csv) · [Brier intervals](evidence/sign15-blocks.csv) · [Hit-rate intervals](evidence/sign15-accuracy-blocks.csv)

## 4. Corrected estimands and retained decisions

The masked-outage 7-day interval now resamples synchronized daily sums and episode counts jointly for the episode-weighted estimate. An equal-day estimate and its own interval sit beside it. For the timing gain distortion, the episode-weighted change is **−0.000356 Brier** with interval **−0.001255 to +0.000452**. The equal-day change is **−0.000870** with interval **−0.001942 to +0.000092**. For the tree versus HAR, the changes are **−0.001056 bp** at equal episode weight and **−0.002834 bp** at equal day weight. Only **two matched episodes exceeded an hour**. [Corrected masked-gap estimates](evidence/masked-estimands.csv)

The four-bar and 24-bar ridge values describe frequency persistence across windows with different physical end times. The recorded **15.96%** denotes frequency agreement across those windows. The failed gate stands. Scattering is closed for its tested formulation. Synchrosqueezing is closed for its tested detector. Mamba remains untested and deferred. Frozen Chronos-2 remains below the incumbent. The tested sizing rule remains closed. The retired research timers and observers were verified inactive and disabled. [Ridge interpretation](evidence/ridge-interpretation.csv) · [Read-only service check](evidence/operations-readonly.txt)

[Reproduction commands and archived opportunities](RECOVERY.md) · [Independent checks](evidence/verification.txt)
