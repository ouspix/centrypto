# Centrypto historical research closeout

**The one-hour volatility forecast transferred to another venue, but a tree fitted on that venue performed better.** Matching the missing Hyperliquid candles to official five-minute ranges narrowed the directional uncertainty without identifying which forecast wins on all paths. Turning the volatility forecast into recurring states or transition sequences reduced predictive accuracy. The completed historical economic test still gives no evidence that the tested sizing rule benefits after costs. [Earlier full-program results](../dsp-program-continuation/README.md)

## 1. Cross-venue volatility

Downloaded and checksum-verified all **52 official Binance USD-M futures monthly native-minute files** for BTCUSDT, ETHUSDT, SOLUSDT and XRPUSDT. The market date cutoff stays unchanged. Native Binance prices remain a separate tape and never fill Hyperliquid gaps. Binance timestamps identify candle events and closes. Historical receiver timestamps are unobserved, so exclusive-close availability is an assumption. The stress scenario presents the previous completed five-minute candle when the assumed delivery time is 15 seconds later. [Binance public data specification](https://github.com/binance/binance-public-data/blob/master/README.md) · [File receipts](evidence/sources.json)

All four contracts and all seven May–November folds passed the registered coverage floor. There are **246,528** scheduled and **246,192** scored opportunities over **214** UTC days. All scheduled origins are feature-eligible at the main assumed clock. The 336 unscored rows are the 12 hour-path maturity purges per contract per month. Native venues share dates and market shocks, so this is a venue transport test on exposed history. [Coverage](evidence/venue-coverage.csv)

| Pair, comparator then candidate | Pinball loss gain (bp) | 95% synchronized seven-day interval |
|---|---:|---:|
| Binance recent volatility → frozen Hyperliquid tree | +0.634 | +0.532 to +0.736 |
| Binance multi-horizon linear baseline → frozen Hyperliquid tree | **+0.259** | **+0.195 to +0.323** |
| Binance-fitted tree → frozen Hyperliquid tree | **−0.123** | **−0.158 to −0.089** |
| Frozen transfer → preceding-month Binance calibration | +0.036 | +0.018 to +0.054 |
| Binance multi-horizon linear baseline → frozen transfer under delay | +0.146 | +0.086 to +0.206 |

Loss is the mean of p50, p80 and p95 pinball in basis points. Positive gains favor the candidate. The uncalibrated transfer beat the Binance linear reference in **every contract and month**, but lost **0.572 bp** against it in the prespecified high-volatility group. Binance’s own tree beat its linear baseline by **0.382 bp**. Local fitting remains the strongest of the named controls for this target. Source clock, margin currency, native activity differences and cross-asset dependence limit conclusions. [All scores, regime slices and leave-outs](evidence/venue-results.csv) · [Protocol](PROTOCOL.md)

## 2. Shared-path directional missingness

The original tape contained **83,915** mature forecastable rows with unknown outcomes. The first audit found only one compatible partially observed five-minute bucket, since the original recovery preferred complete minute evidence. The expanded audit found **4,183** all-missing buckets with exact native venue five-minute OHLC from the prior archived candleSnapshot. The availability assumption is still historical candle close. Conflicting complete source bars remain outside this sensitivity. [Addendum](AGGREGATE_ADDENDUM.md)

| Sensitivity | Result |
|---|---:|
| Original unrestricted rowwise gain bounds | −0.00038705 to +0.00045305 Brier |
| Rowwise bounds with necessary aggregate constraints | **−0.00034106 to +0.00040933** Brier |
| Common hypothetical path with upper extreme as early as feasible | +0.00004237 Brier |
| Common hypothetical path with upper extreme as late as feasible | +0.00004218 Brier |

The constraints rule out upper-first for 9,652 unknown rows and lower-first for 9,396, forcing resolved membership for 4,472 rows. The two constructed scenarios supply one OHLC per instrument-minute and reproduce each admitted bucket exactly. Neither changes any of the **619,283** original identified outcomes. Each gives 15,930 additional hypothetical labels with **67,985** unknowns remaining. These additions are feasibility demonstrations, not historical recordings. The narrowed bounds still relax the exact joint ordering problem beyond the verified aggregates and are conservative. The two constructed paths do not define extremal feasible bounds. The direction experiment is closed as a small observed-path association with unresolved full-calendar sign. [Original and shared-path evidence](evidence/overlap-summary.json)

## 3. Pattern atlas and supervised gate

Ran six fit-only states plus an unknown state on the retained continuous one-hour risk forecast and its past context. The calendar recorded **229,444** raw state onsets and **48,517** separated episodes. The novelty rule left **37,813** forecastable origins unassigned. The atlas publishes every state and ordered pair, including unsupported ones, and representative examples chosen by geometric distance alone. [State inventory](evidence/atlas-states.csv) · [Transitions](evidence/atlas-transitions.csv) · [Examples](evidence/atlas-examples.csv)

| p80 forecast comparison on 620,568 matched rows | Gain (bp) |
|---|---:|
| Calibrated tree → continuous residual features | +0.0110 |
| Continuous → current state and duration | −0.1356 |
| Continuous → ordered transition and duration | −0.1406 |
| Unordered pair → ordered transition | −0.0067 |

The continuous residual adjustment had a wide interval spanning zero. Discretization lost predictive information. Including transition order did not improve the order-destroyed control. The atlas has descriptive value. It does not justify learned tokenization, another foundation model, or a trading policy. [Atlas scores](evidence/atlas-results.csv) · [Sealed atlas protocol](ATLAS_PROTOCOL.md)

The bounded April self-supervision gate trained two raw 32-unit RV encoders on earlier labels only. Their p80 gains versus the frozen tree were **−0.0115 bp** and **−0.1246 bp** on 71,799 common outcomes. Neither met the **+0.05 bp** development gate. The revised pretraining experiment did not advance. [Supervised gate](SSL_GATE.md) · [Per-seed results](evidence/ssl-gate.csv)

## 4. Actual audio and prior economic results

The feasibility audit verified **eight official conference pages** with media references and final transcript links. Only three conferences predate the initial April fitting cutoff. The captured pages and pinned local research archives supply **zero verified incremental receiver clocks**, and no exact full-content publication timestamp for a conservative post-release test. The gap prevents a defensible latency experiment. Releasing a finalized transcript at the conference start would leak later speech. The previous narrow Fed headline result remains intact. [Audio register](evidence/audio-feasibility.csv) · [Historical adapter specification](../dsp-program-continuation/EVENTS.md) · [Federal Reserve archive](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm)

The earlier fixed sizing test remains the economic conclusion. It lost **142.46 USDC**, against **135.79 USDC** for constant sizing at matched exposure. The earlier unresolved TRUMP exit cannot make the original candidate profitable under the frozen cost model. Cross-venue forecasting gains supply no new execution evidence. [Economic evidence](../dsp-program-continuation/README.md#does-any-fixed-historical-decision-benefit)

[Completed, gated and data-blocked work](STATUS.md) · [Reproduction](RECOVERY.md) · [Independent score verification](evidence/verification.json)
