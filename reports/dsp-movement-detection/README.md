# Historical detection of Hyperliquid movements

The frozen timing model gave **829 distinct movements at least 60 seconds of warning**, with **11.12 verified no-crossing alarms per UTC day**. The calibrated incumbent gave 394 early warnings at 8.13 no-crossing alarms per day. The timing model's median warning lead was **2 min 59 sec to 3 min 59 sec**. It warned about **0.57%** of observed episodes under the one-alert-per-slot rule and the primary April threshold. [Sealed protocol](PROTOCOL.md) · [Full warning scorecard](evidence/warning-scorecard.csv)

A separate minute-close detector confirmed **133,851 of 145,186 observed episodes** after the crossing. Its median delay was between **0 and 60 seconds**, using the archive's publication clocks. These are retrospective results over exposed history. The primary evidence uses native Hyperliquid observations through the original December 1, 2026 07:40 UTC cutoff. [Confirmation scorecard](evidence/confirmation-scorecard.csv) · [Recovery and reproduction](RECOVERY.md)

## Frozen benchmark reproduced first

The study verified 40 inherited input members, the original April scores, and the saved five-minute forecast probabilities. It recovered the timing and incumbent scores on all active original origins, and reconstructed the recent-volatility probability calibration from the original April labels. It reproduced the published actual-clock warning counts before building the new event catalog. [Verified input members](evidence/input-verification.json)

| Original strict-path stage | Native outcomes | Recent vol Brier | Incumbent Brier | Timing Brier |
|---|---:|---:|---:|---:|
| June–July | 205,575 | 0.215353 | 0.205088 | 0.202740 |
| August–December cutoff | 436,054 | 0.216319 | 0.204459 | 0.201563 |

The prior one-alert-per-slot replay reproduced **6,201 alerts and 1,946 qualifying contract-origins** for the incumbent and **9,794 alerts and 3,287 qualifying contract-origins** for the timing model, including its one-minute lag sensitivity. The new primary metric counts only the first crossing of a distinct episode. [Brier reproduction](evidence/benchmark-brier.csv) · [Causal alert reproduction](evidence/benchmark-causal-alerts.csv)

## What counts as one movement

The threshold is the original symmetric one-trailing-volatility-unit barrier around the available five-minute origin anchor. Adjacent crossing origins for the same contract form one episode. A full non-crossing origin permits rearm. Unknown origins interrupt observed runs and can bridge them in the missing-data bounds. The catalog was constructed before ranking any forecast alerts. The timing reference retains minute intervals, with exact trade times for **seven** independently verified crossing origins. Direction stays unknown when the first crossing side cannot be determined. [Coverage](evidence/coverage.csv) · [Protocol](PROTOCOL.md)

| Evaluation partition | Eligible contract-origins | Proved crossing | Proved no crossing | Unknown |
|---|---:|---:|---:|---:|
| June–July | 220,521 | 141,559 | 70,814 | 8,148 |
| August–December cutoff | 458,396 | 299,324 | 149,077 | 9,995 |
| **Total** | **678,917** | **440,883** | **219,891** | **18,143** |

The frozen evaluation index has 52,695 origins after the original start purges. It excluded 58,813 inactive contract-origins; five additional calendar origins within the evaluation spans were outside the split index. Crossing existence was verifiable for **97.33%** of eligible contract-origins. The 440,883 verified crossing origins collapsed to **145,186 observed starts**. Bounds on the true count are **145,179–163,329**.

A movement was in a market-wide burst if at least three different contracts started episodes in its five-minute origin bin or either adjoining bin. **144,298** observed episodes met that condition, and **176** were isolated. All 14 contracts started episodes within that 15-minute neighborhood for **233** origin bins. The widespread overlap is specific to the one-volatility-unit threshold and neighborhood definition. [Burst counts](evidence/burst-counts.csv)

## Advance warnings

All arms ranked the same eligible contracts at origin plus one second. Each arm could alert on at most one contract per origin. The primary cutoffs used 858 of 8,586 April decision slots. Actual evaluation burden varied. A false alarm here is a warning on a verified no-crossing origin. Warnings after the required lead cutoff, duplicate warnings within an episode, and uncertain warnings have separate counts.

| Frozen arm | Alerts per UTC day | Verified no-crossing alarms per day | Distinct early catches | Early catches per 100 alerts | Observed episode recall |
|---|---:|---:|---:|---:|---:|
| Recent volatility | 24.44 | 8.34 | 513 | 11.41 | 0.353% |
| Calibrated incumbent | 33.70 | 8.13 | 394 | 6.35 | 0.271% |
| Timing tree | 53.23 | 11.12 | **829** | 8.46 | **0.571%** |

![Distinct movement recall versus verified false alarms](evidence/recall-vs-false-alarms.png)

The plotted settings were fixed in April at 2.5%, 5%, 10% and 20% of slots. At the 5% setting the timing tree gave 445 observed early warnings at 6.28 no-crossing alarms per day. At the incumbent's primary 10% setting it gave 394 at 8.13 per day. This is a descriptive comparison of two predeclared settings. The timing tree's extra 435 catches over the incumbent came with **19.53 more alerts and 2.99 more verified no-crossing alarms per day**. Its paired seven-day interval was **+1.66 to +3.03 distinct catches per day**. Recent volatility was more efficient per alert at the primary setting. Each arm's median conservative lead was **179 seconds** on its own catches. The timing tree's conservative 10th to 90th lead percentiles were **119–239 seconds**. Adding a one-minute availability delay reduced its verified catches to **468**. [April cuts](evidence/warning-thresholds.csv) · [Synchronized intervals](evidence/warning-blocks.csv)

Most warning gains were concentrated in particular contracts, with ZEC contributing **152** of the timing tree's net **435** extra catches over the incumbent. Its catch advantage was positive on **136 of 184** UTC dates and negative on 35. The timing tree warned ahead of **448 high-volatility episodes** and **381 quieter episodes**; the incumbent warned ahead of 122 and 272. Of the timing tree's 829 catches, **818** occurred in market-wide bursts and one was isolated. Breakout false-alarm rates are undefined for groups that require an observed crossing to classify. [By-contract catches](evidence/catch-by-asset.csv) · [Concentration](evidence/concentration.csv)

### What unknown paths could change

| Arm | Early catches compatible with the native record | Recall envelope | No-crossing false alarms per day |
|---|---:|---:|---:|
| Recent volatility | 513–839 | 0.314%–0.578% | 8.34–8.76 |
| Calibrated incumbent | 394–635 | 0.241%–0.437% | 8.13–8.29 |
| Timing tree | **829–1,382** | **0.508%–0.952%** | **11.12–11.16** |

The bounds allow unknown crossings, alternative timing within each permissible minute, and uncertain rearm through gaps. Paired bounds cancel alerts on identical keys. The timing tree retained **+210 to +972** distinct early catches versus the incumbent under these conservative bounds. Its **−10 to +869** bound versus recent volatility leaves the sign unresolved. These bounds describe incomplete identification. The synchronized block intervals quantify calendar variation of observed results separately. [Paired missingness bounds](evidence/paired-missing-bounds.csv)

## Confirming a movement after it happens

The second detector emitted on the first available native minute close at least one barrier unit away from the origin anchor. April selected the one-unit threshold from five candidates. The 0.95-unit setting produced 40 verified premature or no-crossing attempts per April day, above the five-per-day calibration ceiling. On the outer history, **361,894 attempts** produced **133,851 distinct confirmations**, **228,043 duplicates** and **zero verified premature or no-crossing attempts**. The zero is largely structural. A close one full unit away already proves the same barrier was touched somewhere in the minute path. Confirmation measures how quickly that movement becomes observable from closes.

The median delay interval was **0–60 seconds**, and **32,815** confirmations took more than a minute even under their minimum possible delay. With another minute of data delay the median shifted to **60–120 seconds**, and **133,729** episodes were still confirmed within the registered replay window. Observed confirmation recall was **92.19%**, with a seven-day interval of **91.74–92.52%** and a conservative missing-outcome envelope of **81.95–100%**. Most crossing times and some data receipts are interval-valued or assumed. The sensitivity illustrates the effect of an extra minute of delivery without reusing later observations. [Calibration](evidence/confirmation-calibration.csv) · [Timing and uncertainty](evidence/confirmation-blocks.csv)

## Does multiscale energy create the warning?

The two matched learners share 275,950 fitting rows, the original timing learner, and the same feature eligibility and April alert procedure. Adding the existing causal energy and envelope summaries yielded **555** verified early catches versus **405** with price, activity and trailing volatility alone. It increased alerts from **56.34 to 65.18 per day**, and verified false alarms from **14.24 to 15.79 per day**. At the 180 shared catches both arms had identical lead by construction, since the decision clock was fixed. The paired missing-outcome bound was **−39 to +385** catches.

This establishes an observed operating trade-off. The experiment leaves an energy advantage at comparable workload unresolved. Keep the previously tested scattering and synchrosqueezing formulations closed. A new transient detector would need an observable onset label and the simple energy control. Keep Mamba and Chronos-2 deferred under the existing ordered-history and simple lagged-peer gates. [Matched catch comparison](evidence/matched-catches.csv) · [Method history](../dsp-native-audit/METHOD_REGISTER.md)

## Four historical examples

All timestamps below are UTC. Each example is linked to its archived episode or alarm record.

| Example | What happened |
|---|---|
| Early catch, NEAR on June 1 | The timing tree warned at **17:25:01**. The first upward crossing was in **17:29:00–17:29:59.999**, giving **239–299 seconds** of lead. |
| Late confirmation, kPEPE on June 1 | The first upward crossing was in **04:00:00–04:00:59.999**. The close detector confirmed at **04:02:00**, **60–120 seconds** later. |
| False alarm, XMR on November 6 | The timing tree warned at **00:25:01**. The price never touched either barrier in that origin's five-minute horizon. |
| Miss, BTC on June 1 | The first upward crossing was in **04:02:00–04:02:59.999**. A warning at **04:00:01** could have given at least 119 seconds of lead, but this arm issued no warning for BTC. |

[Example timing and thresholds](evidence/examples.csv) · [Miss categories](evidence/episode-warning-breakdown.csv)

## Bottom line

At **53.23 alerts and 11.12 verified no-crossing alarms per day**, the timing model caught **829 distinct movements** at least a minute early. A typical catch came about three minutes before the first crossing. It missed **144,357 observed episodes**. There were 96,341 without a warning at the slot, 20,367 where another contract was selected, 26,639 whose crossing was less than 60 seconds from the decision clock on a slot without a warning for that contract, and 1,010 late or timing-ambiguous warnings. Unknown data can move the catch count up to **1,382** and can reverse its advantage over recent volatility. The separate close detector confirms most observed moves after crossing, typically within a minute of the archived clock.
