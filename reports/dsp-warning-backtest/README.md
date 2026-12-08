# Backtest of Centrypto movement alerts

Neither policy made money at the tested fees and slippage. Entering near the alert and exiting at the five-minute deadline gave **-$6,602.35** when taking every priced alert and **-$3,029.23** for the stronger half. Each position used 1,000 USDC. The stronger half took fewer trades, so net per trade is the comparable measure.

| Near-immediate entry | Priced / issued | Before fees and slippage, with funding | Taker fees | Slippage | Net USDC | Net per priced trade |
|---|---:|---:|---:|---:|---:|---:|
| All alerts | 4,742 / 5,098 | $36.92 | $4,268.10 | $2,371.17 | **-$6,602.35** | -$1.39 |
| Stronger half | 2,302 / 2,484 | $193.68 | $2,071.87 | $1,151.04 | **-$3,029.23** | -$1.32 |

With zero slippage and the same fees, totals were **-$4,230.85** and **-$1,878.10**. The all-alert total includes the stronger half. The alerts outside the stronger half added -$3,573.13 on 2,440 priced trades. Seven-day resampling intervals for average net per priced trade are -$1.50 to -$1.27 for all alerts and -$1.44 to -$1.18 for the stronger half.

| Original period | All alerts net USDC (priced trades) | Stronger half net USDC (priced trades) |
|---|---:|---:|
| June–July | -$2,382.04 (1,637) | -$1,157.66 (835) |
| August–December 1 | -$4,220.31 (3,105) | -$1,871.57 (1,467) |

The separate schedule on the same historical dates also lost money at near-immediate entry. The all-alert and stronger-half totals were -$1,880.92, -$759.37, covering 1386 of 1472 and 657 of 701 alerts, respectively.

## What the alerts tell us

**The alert predicts a direction for the first move.** It uses recent one-minute returns and ranges as clues, then estimates which eligible coin will cross its upper or lower threshold first with at least 60 seconds of lead. Its confidence score is the estimated chance of that particular coin-and-direction call. The forecast target ends at the first crossing. Move size, speed, and follow-through after the crossing are separate questions. [Model target](../dsp-movement-joint/PROTOCOL.md)

**Confidence helps prioritize warnings.** The stronger half retained 341 of 484 verified correct warnings while issuing 2,484 of 5,098 alerts. In the trade replay its average result improved by $0.08 per priced trade versus all alerts. On its own, the confidence score did too little to cover the roughly 0.14% modeled round-trip cost. [Warning study and outcome bounds](../dsp-warning-issuance/README.md)

**Trade value depends on how much price moves in the predicted direction after entry.** Centrypto's separate five-minute size forecast estimates absolute close-to-close return. The replay here uses only the signed alert and its confidence score. Whether a forecast of the remaining signed return can select trades that clear costs is an open question. The economic conclusion applies to the tested entries and five-minute deadline. [Size forecast definition](../dsp-program-continuation/TARGET_REGISTER.csv)

## Entry timing and data coverage

Waiting until the next minute priced 4,954 of 5,098 calls and 2,397 of 2,484 stronger calls. The totals were **-$6,897.53, -$3,234.59**. The later entry uses the native minute opening print as a price proxy, with the candle timestamp as the execution clock.

A supplementary favorable-price check gave every priced signal the low of the alert minute when buying or its high when selling, while keeping the five-minute exit and the same trading costs. It also credited possible funding receipts and ignored funding charges. Even that assumption returned **-$3,081.46, -$1,413.54** on 4,963 and 2,400 alerts. These results cover alerts whose entry candle and exit open were available.

Unpriced near-immediate trades remain in the ledgers. Available trade windows from Reservoir numbered 170 of 170 days. The partial SQD recovery returned 87 successful windows in 143 stored attempts out of 286 requested windows. The remaining requests did not need to finish for the native-minute comparison. The replay also used the late-November native recorder, the December 1 Tardis tape and previously cached native windows. Each accepted timestamp had to reconcile with the native minute or the independently checked five-minute price and trade count. The replay kept all unpriced alerts in the ledger. The unresolved all-alert trades would need to average $19.03 net to offset the priced loss. Unresolved stronger alerts would need $17.11 each. These are arithmetic break-even values, with no assertion about the unobserved trades.

## Trading assumptions and replay

The original saved network call chooses a long or short in one of 14 native Hyperliquid perpetual markets. The stronger half uses the April confidence cutoff from the earlier forecasting study. The near-immediate proxy starts at the first verified native print from two seconds after the minute begins and exits at the first verified print in the minute that starts at the five-minute deadline. Positions are fixed at 1,000 USDC at entry and use separate capital when they overlap. The replay includes incorrect alerts and trades with no verified movement. It uses no profit targets or stops.

The cost model charges Hyperliquid’s published base taker fee of 4.5 basis points on each fill and moves both prices against the trade by 2.5 basis points per side. The slippage value is an assumption. Published trades supply execution-price proxies, and realized funding uses the latest native minute close as a price proxy. The code prices additional slippage levels and checks both trade directions, fee arithmetic, funding, timestamp boundaries and the relationship between the two alert groups. [Venue fees](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) · [Funding](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding)

Run `bash reports/dsp-warning-backtest/run.sh` from the repository root with the archived inputs and print caches. The inputs come from the [alert issuance study](../dsp-warning-issuance/RECOVERY.md), the [corrected benchmark](../dsp-joint-clock/RECOVERY.md), and the native minute and settled funding archives. Add `--fetch` to populate the historical print cache. Archive availability can change a fresh run.

[Near-immediate results](evidence/summary-tick.csv) · [Next-minute results](evidence/summary-candle.csv) · [Slippage sensitivity](evidence/slippage-tick.csv) · [Favorable entry check](evidence/optimistic-entry.csv) · [Trade ledger digests](evidence/ledger-hashes.json) · [Verification](evidence/verification.txt) · [Locked policy](PROTOCOL.md)
