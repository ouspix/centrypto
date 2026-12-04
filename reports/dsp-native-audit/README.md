# Centrypto native-evidence and DSP study

**The one-hour volatility tree and the five-minute move-timing model remain the reference forecasts.** On observed native Hyperliquid outcomes, the hour-risk tree beat recent volatility, ridge, and HAR; none of those comparisons has an identified sign across the full mature calendar. Adding directly observed endpoint returns strengthened the sample for testing signed direction. The predicted median still lost to zero at 15, 60 and 240 minutes. The tested sizing rule is closed. This study uses previously examined historical dates and preserves the earlier forecast vintages. [Sealed protocol](PROTOCOL.md) · [Earlier follow-up](../dsp-binance-parity/FOLLOWUP.md)

## 1. What the native volatility tape proves

The calendar had 862,848 contract-times. Of those, 1,176 were immature and 70,891 were excluded by the frozen active mask. The source does not identify a definitive listing or halt status for every masked origin. All 790,781 remaining origins had finite predictions from both arms. We know 620,568 native outcomes, and 170,213 remain unknown natively.

| Fixed comparator | Observed gain | Binance parity gain | Native bound with observed increments |
| --- | ---: | ---: | ---: |
| Recent volatility | +0.898 bp | +0.902 bp | −0.653 to +1.400 bp |
| Ridge | +0.339 bp | +0.347 bp | −0.744 to +0.734 bp |
| HAR | +0.372 bp | +0.886 bp | −4.190 to +1.508 bp |

Each interval is a conservative identification bound. Observed outcomes keep their scores. Each unknown outcome is allowed to vary jointly across all three quantiles, using the original day denominators. An individual pinball loss can grow without limit. The paired loss difference has a constant upper tail because both losses have the same slope beyond their forecasts. The extrema occur at the permitted floor or a forecast knot. The floor uses disjoint observed log-price bridges, with squared displacement divided by the number of increments. Overlapping forecast hours share some unobserved prices, so each row's extreme may not be jointly attainable. The separate synchronized calendar intervals quantify sampling variation. [Bounds and nonnegative-only sensitivity](evidence/bounds.csv) · [Coverage](evidence/bounds-coverage.csv) · [Calendar intervals](evidence/bounds-blocks.csv)

Price-path substitution alone moved the tree–HAR comparison very little on matched outages. The larger gain in the real inferred cohort coincides with poorer input coverage. Among inferred rows outside the aggregate-rejected buckets, the tree gained **4.925 bp** over HAR when at most half the past hour was observed, versus **0.431 bp** with a fully observed past hour. These descriptive groups also differ in period and market conditions. The masked replay held input vintages fixed, so it remains unclear how much of the gap is due to the history mask itself. [Input-coverage diagnostic](evidence/har-cohorts.csv)

## 2. Binance substitution with known answers

We sampled 5,000 historical outage draws and found adequate complete-history matches for 3,882, or **77.64%**. Matching used same-contract duration, nearby month, session and available pre-gap scale and activity. Simultaneous gaps with the same start were shifted together. We held the matched forecasts fixed, removed the hidden prices before choosing anchors, and ran the accepted projection. Most supported episodes were one-minute outages. Only **two matched episodes exceeded an hour**, so lengthy failures remain largely unresolved.

On **52,841** paired one-hour outcomes, substitution changed tree advantage by **+0.00132 bp** versus recent volatility and **−0.00106 bp** versus HAR, using equal episode weights. Both seven-day intervals crossed zero. Realized volatility changed by **0.756 bp** on average in absolute terms. In the equal-episode decomposition, signed changes in squared-return contribution averaged **+5.10 bp²** at entry, **+1.93 bp²** inside the segment and **+14.74 bp²** at return to the native tape. These sums describe signed changes in realized variance, separate from absolute volatility error.

On **3,953** verified timing opportunities, about **10.4%** differed on the exact first-touch minute including no touch, and **4.86%** differed on hit versus no hit, using equal episode weights. The timing model's gain remained positive, moving from **+0.00299 to +0.00263 Brier**. Aggregate checking with independently available locked candles is reported separately. An additional oracle check uses native aggregates solely as truth and excludes many more reconstructed paths. [Masked comparisons, duration, anchors and instruments](evidence/masked-summary.csv) · [Matching coverage](evidence/masked-match-coverage.csv)

## 3. Endpoint direction with native prices

Native entry and terminal minute opens identify the endpoint return without an interior price path. The exact instrument ID, two exchange-event times, and two receipt clocks or their original availability assumptions were checked. The original intact-path comparison remains available and the archive lacks a separate complete point-in-time halt and listing ledger. No relaxation was applied to volatility or barrier timing.

| Horizon | Newly scored native endpoints | All native endpoints | Median gain vs zero | Three-quantile gain vs recent volatility | Gain from model location vs its own zero-centered quantiles |
| --- | ---: | ---: | ---: | ---: | ---: |
| 15 min | 74,837 | 766,696 | −0.0031 bp | +0.0576 bp | −0.0006 bp |
| 60 min | 145,660 | 765,520 | −0.0270 bp | +0.1200 bp | −0.0120 bp |
| 240 min | 220,227 | 761,522 | −0.1484 bp | +0.5052 bp | −0.0662 bp |

The distribution forecasts improved while their predicted location added no measurable directional value. Secondary equal-day sign accuracy on nonflat returns was **50.73%, 50.37%, and 49.62%** respectively, with zero predictions counted as half credit on that metric. Flats remain explicit. [All original, recovered and union cohorts by month](evidence/endpoints.csv) · [Calendar intervals](evidence/endpoint-blocks.csv)

## 4. Pooling and one risk-alert use

The fixed four-contract comparison again gives transfer gains of **−0.109 bp** against the four-only fit and **+0.030 bp** against the 14-contract fit on the same 210,528 keys. The ten other contracts contributed **+0.020 bp** against their pooled local model on 526,320 keys. In high volatility, the all-14 gain against local fitting was **−0.093 bp** by equal UTC day and **+0.043 bp** by equal instrument. The weighting and training pool matter. [Native Binance summaries](evidence/pool-composition.csv)

April fixed a 10% development alert burden using predicted probability of a touch in minutes two through five. At retrospectively matched burden of **71,334 alerts per arm**, the timing model caught **39,406** verified moves with a full minute of lead, versus **38,037** for the calibrated incumbent. Verified false alerts averaged **167.74 vs 169.17 per UTC day**. With one additional minute of delay, the verified catch advantage fell from **1,369 to 936** and false alerts averaged **254.53 vs 253.60**. Unknown outcomes can reverse the matched-burden catch advantage. The native bound at the initial clock is **−616 to +2,247** additional catches. Fixed-threshold counts and unequal realized burden are shown separately. This establishes a limited historical risk-monitoring comparison. [Alert results](evidence/risk-alert.csv) · [Native missing-outcome bounds](evidence/risk-alert-missing-bounds.csv)

The earlier sizing replay remains negative at **−142.07 USDC versus −135.21 USDC** for constant exposure at matched size under the Binance exit assumption. No threshold was retuned. The descriptive pattern atlas, the failed supervised gates and the audio and news availability limits remain part of the evidence. The four synthetic pairs remain low-resolution diagnostics. All five retired timers and both retired observers were verified inactive and disabled. [Economics and retained decisions](../dsp-binance-parity/FOLLOWUP.md) · [Read-only service check](evidence/operations-readonly.txt)

## 5. DSP and sequence decisions

| Method | Result on the declared question | Decision |
| --- | --- | --- |
| Causal wavelet scattering | Second order gained **−0.00145 bp** vs same-support simple energy and **−0.00220 bp** vs first order. Simple energy gained **+0.0611 bp** vs the frozen tree on 555,636 native rows. | Retain the simple summaries as a benchmark. This scattering formulation adds no useful increment. |
| Synchrosqueezing | At four bars of delay, **15.96%** of identified native ridges agreed with the 24-bar-later frequency within 20%. Persistence was **5.72%**, versus **6.05%** under the volatility-matched sign surrogate. | Development gate failed. |
| Mamba | Ordered older blocks gained **−0.0142 bp** against the recent-hour control and **+0.0074 bp** against shuffled order on 71,799 native April outcomes. | Mamba untested, deferred on current evidence. |
| Frozen Chronos-2 | Same-origin peers gained **+0.0148 bp** overall on 110,849 native five-minute outcomes, with a seven-day interval spanning zero. Peers plus covariates lost **0.0071 bp** against peers alone. The peer model trailed the frozen size blend by **0.1521 bp**. | Keep the incumbent. Peer information helped mainly on the other ten contracts and missed the 0.50 bp usefulness threshold. |

The tests support volatility forecasting and limited move timing. They provide no additional evidence of signed direction or economic benefit. [Exact settings, comparable earlier runs, uncertainty and compute receipts](METHOD_REGISTER.md) · [Execution and recovery](RECOVERY.md) · [Independent checks](evidence/verification.txt)
