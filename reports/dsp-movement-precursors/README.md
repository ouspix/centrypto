# Does recent price action identify the next contract to move?

**The observed gain was small at the same alert clocks.** Recent price and activity increased distinct early catches from **1,401 to 1,428** on **5,098 identical alert slots**, or **27 extra moves**. Both outer periods improved by count. The seven-day interval across the whole sample ran from **−0.10 to +0.40 catches per day**, and the missing-outcome bounds ran from **−725 to +795** catches. The fixed-clock comparison leaves the incremental warning advantage unresolved. [Scorecard](evidence/scorecard.csv) · [Paired uncertainty](evidence/paired-calendar.csv)

Price had moved a median **0.114 of one barrier width** from its current anchor on the 541 catches made only by the pattern arm. It lost 514 catches the distance comparator had made. Among alerts while price was still well inside its current band, combining both reference windows gave **693 versus 703** catches. The existing pattern features remain a candidate for current-window investigation, for which the observed improvement was small in both periods. [Changed catches](evidence/extra-catch-displacement.csv) · [Frozen protocol](PROTOCOL.md)

## 1. Reproduction and archive audit

We verified **38 archived input digests**, reconstructed **62,735** prior selected alerts, and matched their original keys, statuses and possible episode keys. The primary and near-nine-false-alarm comparisons reproduced in both evaluation periods. All audited alert settings kept the same published catch counts, no-crossing counts and catch bounds. [Reproduction and audited categories](evidence/reference-reproduction.csv)

| Frozen cadence and April setting | June–July catches | August–December cutoff catches | Total catches | Verified no-crossing alarms/day |
|---|---:|---:|---:|---:|
| One minute, primary | 603 | 1,261 | **1,864** | 15.81 |
| One minute, lower setting | 330 | 697 | **1,027** | 8.52 |
| Five minutes, primary | 365 | 612 | **977** | 8.97 |

We checked both reference buckets against the actual **origin plus one second** decision, the inclusive 60-second lead threshold and the exclusive five-minute horizon end. The audited lookup distinguishes verified no crossing, distinct successes, insufficient lead, a crossing interval that straddles the lead or end cutoff, and insufficient evidence. Duplicate alerts remain separate. The row-level flags also retain situations in which a crossing might already have occurred before the decision. [Category transitions](evidence/reference-transitions.csv) · [Bucket coverage](evidence/reference-buckets.csv)

The one-minute primary policy's **934** previously unresolved alerts split into 493 straddling the lead cutoff, 117 with proved insufficient lead, 9 straddling the horizon end, 203 with missing outcome evidence, and 112 still unresolved on timing. Among alerts previously called duplicates, **127** have an audited short-lead label and **63** straddle the lead cutoff. The five-minute primary policy's **2,758** unresolved alerts split into 825 straddling the lead cutoff, 432 with proved insufficient lead, 1,334 with missing outcome evidence, and 167 still unresolved on timing. The ledger retains repeated-episode flags alongside these timing categories.

There were **78 evaluation contract-minute rows** and **28 April rows** whose earlier binary label treated an absent in-scope following bucket as ruling out a catch. All 106 became unknown. None affected the published selected-alert counts or bounds. The audit found zero missing in-scope buckets among the previously issued alerts, distinct from existing buckets with incomplete native paths and entirely out-of-scope buckets. [Full opportunity label changes](evidence/opportunity-label-changes.csv)

## 2. What the frozen model missed

The miss ledger checks all **145,186** observed episodes at both cadences. It retains every eligible warning clock, the affected contract's archived score and rank, whether it cleared the cutoff, the top-ranked instrument and which instrument received the alert. Feasibility requires enough lead for the entire crossing interval. The hindsight selector enforces one contract per clock, one catch per episode, and the actual per-UTC-day alert cap for each frozen policy. [Miss summaries and every contract](evidence/miss-summary.csv) · [Full ledgers and recovery](RECOVERY.md)

| Episode accounting | One-minute cadence | Five-minute cadence |
|---|---:|---:|
| Observed episodes | 145,186 | 145,186 |
| No clock with verifiable 60-second lead | 2,055 | 69,725 |
| Feasible clock, no usable score for that contract | 9,913 | 391 |
| At least one eligible scored warning | 133,218 | 75,070 |
| Lost to competing episodes sharing a slot | 13,165 | 40,344 |
| Maximum without a daily alert cap | 120,053 | 34,726 |
| Lost when the actual daily cap is enforced | 113,546 | 29,135 |
| **Maximum with the actual daily cap** | **6,507** | **5,591** |
| Actual distinct early warnings | 1,864 | 977 |
| Remaining ranking and threshold gap to the capped upper bound | 4,643 | 4,614 |

The hindsight maxima are upper bounds for the measured daily quotas. Both maxima happened to equal the total number of alerts issued. A per-asset count of that flow is one feasible allocation, since several allocations may attain the same maximum.

On the one-minute clock, **131,146** score-feasible episodes never cleared the cutoff. Another **208** cleared at least once but were outranked on all qualifying opportunities. **11,114** score-feasible episodes had another contract get an alert at a qualifying clock. That flag overlaps threshold and ranking categories, so it cannot be added to them. On the five-minute clock, 74,000 score-feasible episodes never cleared the cutoff and 93 were always outranked on eligible above-cutoff opportunities.

| Contract | 1m score-feasible | 1m caught | 5m score-feasible | 5m caught |
|---|---:|---:|---:|---:|
| BTC | 10,233 | 0 | 5,622 | 21 |
| ETH | 10,381 | 3 | 5,719 | 6 |
| HYPE | 9,822 | 88 | 5,287 | 11 |
| LIT | 10,134 | 362 | 5,628 | 30 |
| NEAR | 10,029 | 175 | 5,492 | 19 |
| PUMP | 9,727 | 324 | 5,279 | 27 |
| SOL | 10,318 | 38 | 5,633 | 8 |
| TRUMP | 7,923 | 115 | 5,070 | 233 |
| VVV | 9,461 | 261 | 5,373 | 49 |
| WLFI | 6,135 | 79 | 4,046 | 371 |
| XMR | 9,912 | 131 | 5,697 | 52 |
| XRP | 10,178 | 33 | 5,659 | 13 |
| ZEC | 10,000 | 148 | 5,204 | 15 |
| kPEPE | 8,965 | 107 | 5,361 | 122 |

The full per-contract summary includes threshold and ranking categories, coverage and one feasible capped-oracle allocation.

## 3. Distance versus pattern inputs

All three fits used the same **180,000** earlier observations, including **22,716** positives, and the same tree learner. The distance comparator sees frozen width, signed distances to both barriers in units of width, offset, contract, and causally known current and previous crossing states. A received native extreme can prove a crossing, and complete received support is needed to prove an earlier bucket clear. Unknown states remain explicit. The other arms add recent price/activity and then multiscale energy/envelopes. Completed episode IDs and the future anchor are outside the feature matrices. The archived one-minute head remains an external comparator. [Fit and timing ledger](evidence/run.json) · [Feature and label coverage](evidence/feature-coverage.csv)

The primary comparison has 28 predefined candidate minutes per UTC day. Every available clock uses exactly one alert per arm. Across the two outer periods, 5,098 such slots had a common eligible candidate. This separates instrument ranking from a model's choice of when to increase alert volume.

| Same 5,098 alert clocks | June–July | August–December cutoff | Distinct catches | Verified no-crossing alarms/day |
|---|---:|---:|---:|---:|
| Frozen one-minute head | 375 | 751 | 1,126 | 10.88 |
| Simple distance and crossing state | 478 | 923 | 1,401 | 10.85 |
| Add price and activity | **483** | **945** | **1,428** | **10.48** |
| Add multiscale energy and envelopes | 482 | 966 | 1,448 | 10.42 |

Price/activity gained **5** in June–July and **22** in the later period. Both period-specific seven-day intervals include zero. Net gains were **+57** on volatile decisions and **−30** on quiet decisions. Among individual contracts, gains included **NEAR +42, VVV +39, LIT +30 and PUMP +30**. The largest declines were **SOL −72, HYPE −51 and XMR −38**. BTC gained 23 and ETH lost 9. Multiscale added 20 net catches versus price/activity at the fixed clocks, with a decline of one in the first period and an increase of 21 in the second. [Full scorecard](evidence/scorecard.csv) · [Calendar intervals](evidence/paired-calendar.csv)

### Interior, near and the anchor reset

April fixed the interior cutoff at **0.123 barrier units** moved from the current anchor. The near band starts at **0.75 units** and stops before one unit. Distances use the available close at the decision. If the hit belongs to the following window, that close's distance measures position relative to the old anchor.

| Price/activity versus distance, fixed clocks | June–July | August–December cutoff | Both periods |
|---|---:|---:|---:|
| Interior, current reference window | +8 | +18 | **+26** |
| Interior, following reference window | −22 | −14 | **−36** |
| Near, either reference window | 0 | −1 | **−1** |
| All distances, current reference window | +12 | +20 | **+32** |
| All distances, following reference window | −7 | +2 | **−5** |

For interior current-window catches, the pooled seven-day interval was **+0.016 to +0.283 catches per day**. The first-period interval spans zero and the later-period lower endpoint is zero. Missing outcomes leave a possible gain of **−298 to +346** on the pooled comparison. The LIT path gives a concrete case for an independently registered transient test if new evidence later supports it. The present sample does not establish a repeatable, identified precursor beyond distance. At the matched clocks the distance comparator caught 10 near-barrier moves and the price/activity head caught nine. That group provides little evidence about near-barrier rankings. [Distance bands](evidence/distance-bands.json) · [Current and next-window results](evidence/distance-by-window.csv) · [Conditional intervals and bounds](evidence/conditional-paired.csv)

### April-calibrated operating policies

The matched-clock comparison above fixes workload exactly. April also fixed an absolute 858-alert quota and three settings targeting 4, 8 and 16 known no-crossing alarms per day. Each setting issued when its winner crossed the frozen threshold. Actual test workloads differed.

| April policy | Distance catches | Price/activity catches | Distance actual alerts/day | Price/activity actual alerts/day | Verified no-crossing/day, distance → price/activity |
|---|---:|---:|---:|---:|---:|
| 858 alerts | 1,731 | 1,902 | 23.94 | 25.78 | 9.84 → 9.07 |
| 4 false alarms/day | 635 | 769 | 8.78 | 10.60 | 3.51 → 3.69 |
| 8 false alarms/day | 1,111 | 1,506 | 15.41 | 20.84 | 6.36 → 7.32 |
| 16 false alarms/day | 2,357 | 2,768 | 32.94 | 37.80 | 13.36 → 13.37 |

The April-quota result gained **171 catches** at roughly nine verified no-crossing alarms per day and a higher actual alert count. It gained 85 and 86 across the two outer periods. Its missing-path comparison bound was **−338 to +800**. The April 8-alarm operating point had a positive missing-outcome bound, **+68 to +926**, with **5.43 more actual alerts per day**. The distance and price/activity catches at all four of these operating settings were credited in the **following window after the anchor reset**. These are policy trade-offs. They do not establish that the current price path independently forecasts a crossing of its current barrier. [Actual operating points](evidence/scorecard.csv) · [Partial-identification bounds](evidence/identification-bounds.csv)

## 4. Native examples

![Four native candle paths with decision clocks and crossing intervals](evidence/native-price-paths.png)

| Case | Archived observation |
|---|---|
| Far inside, LIT, June 1 | At **05:21:01 UTC**, price had moved **0.085** of one barrier width. The pattern head caught this current-window move. Its first crossing was in the **05:24** minute, at least 179 seconds later. |
| Near the barrier, BTC, July 24 | At **03:04:01 UTC**, price had moved **0.798** of the old width. The next-window crossing was in the **03:06** minute, at least 119 seconds later. |
| Suppressed frozen forecast, VVV, August 22 | At **06:28:01 UTC**, VVV scored **0.4398**, above cutoff, and ranked second. PUMP received the alert. VVV crossed in the **06:31** minute and was missed by the frozen policy. |
| False alarm, WLFI, June 1 | The pattern head flagged WLFI at **04:42:01 UTC**. The archive verifies no first reference crossing in that warning horizon. |

[Minute observations and receipt stamps](evidence/example-native-candles.csv) · [Example selection and scores](evidence/examples.csv)

## Bottom line

With the same 5,098 alert opportunities, the pattern head caught **27 more distinct moves**, with gains of five and 22 in the two periods. Its additional-only catches were typically **11.4% of a barrier width** from the anchor at the decision. The gain is uncertain overall and disappears when far-inside catches are combined across current and reset windows. The narrow same-window interior result, **+8 and +18**, identifies where a precursor could be informative. That result still needs evidence robust to missing outcomes. Keep the distance comparator and frozen one-minute head as references. The deferred DSP and sequence methods had no new runs.

[Runnable study and recovery](RECOVERY.md) · [Regression and ledger checks](evidence/verification.txt)
