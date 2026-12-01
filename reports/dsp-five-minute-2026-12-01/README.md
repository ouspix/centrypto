# Five-minute crypto forecasting after the November candle repair

**Research decision, December 1, 2026.** The most promising candidate for a fresh test is a forecast of the **size of the next five-minute move**. Keep 75% of the existing size forecast and give 25% weight to a recurrent model that reads recent history at several time scales. This blend reduced error in both historical evaluations, including during high volatility. A second candidate estimates **when a large move will occur within the bar**. Signed-return accuracy improved only slightly, and the simulated trades lost money after costs. The evidence supports testing the two risk forecasts on fresh dates. It does not justify changing a trading policy.

## What was measured

The study covered BTC, ETH, HYPE, ZEC, SOL, XMR, NEAR, LIT, XRP, WLFI, VVV, TRUMP, PUMP and kPEPE perpetuals on Hyperliquid. At each five-minute decision, models forecast percentiles of the next close-to-close return and its absolute size. The panel contained 108,956 timestamps and 27 base input channels, including price, activity, executed flow, open interest, funding, basis, clock time, FX and external equity and commodity series. Each series entered when available. Supplementary tests added archived books or news on their observed histories.

| Use of data | UTC period | Scored contract-times |
|---|---|---:|
| Fit models | November 2025–March 2026 | 432,995 |
| Tune and calibrate | April 2026 | 104,416 |
| Nominate candidates | May 2026 | 110,918 |
| First evaluation | June–July 2026, 61 dates | 216,974 |
| Second evaluation | August 1–December 1, 2026, 123 dates through the morning of December 1 | 454,133 |

Both evaluations had been inspected in earlier research. The comparison preserved the original chronological splits, four-hour separation and label-maturity rules. Models faced the same eligible contracts and times. The loss penalizes a missed percentile according to whether the outcome fell above or below it. We averaged across three percentiles, then across scored contracts and times within each UTC date, and gave each date equal weight. Lower loss is better. A gain of 0.01 bp below means a 0.01 basis-point reduction in that forecast loss. Trading P&L is measured separately.

The existing signed-return forecast was an ensemble of five specialists. The existing size forecast was a separate adaptive mixture. The recent-volatility benchmark combined the trailing one-hour and six-hour mean absolute returns, then applied per-coin ratios learned during fitting. Signed-return percentiles were 10, 50 and 90. Move-size percentiles were 50, 80 and 95.

## Which forecasts improved

All numbers are gains in basis points. The existing models' rows show how much improvement was already present before trying a new idea.

| Target and forecast | June–July vs existing | Aug–Dec 1 vs existing | June–July vs recent volatility | Aug–Dec 1 vs recent volatility |
|---|---:|---:|---:|---:|
| Signed return · existing | — | — | 0.05630 | 0.06224 |
| Signed return · blend with three additional models | 0.00347 | 0.00395 | 0.05977 | 0.06619 |
| Signed return · blend with filtered recurrent model | 0.00304 | 0.00322 | 0.05934 | 0.06547 |
| Signed return · blend with tree | 0.00339 | 0.00275 | 0.05969 | 0.06499 |
| Move size · existing | — | — | 0.12289 | 0.14881 |
| Move size · blend with three additional models | 0.01470 | 0.01222 | 0.13759 | 0.16103 |
| Move size · blend with filtered recurrent model | 0.01171 | 0.01217 | 0.13460 | 0.16098 |
| Move size · blend with tree | 0.01721 | 0.01167 | 0.14010 | 0.16048 |

The broad blend kept half the existing forecast and split the other half equally across a quantile tree, a recurrent model with filtered multiscale inputs and a recurrent model with market context. The tree blend was 50/50. April determined the blend weights. May nominated simple recalibration for signed returns and the tree blend for size. The broad blend emerged as a leader when comparing the later results. The distinction matters when choosing what deserves an independent test. [All 48 comparison entries per target, including both benchmarks](forecast-comparisons.csv)

**Direction changed very little.** On later non-flat returns the broad blend called the direction correctly 51.74% of the time, versus 51.69% for the existing ensemble. Its signed loss moved from 6.58704 to 6.58309 bp. The gain of 0.00395 bp had a paired 95% interval of 0.00286–0.00503. This is a repeatable historical difference, but a small one for someone trying to decide whether to buy or sell.

**Move-size forecasts improved more.** Later size loss was 5.08498 bp for recent volatility, 4.93617 for the existing model and 4.92395 for the broad blend. The blend's gain over the existing model was 0.01222 bp, with a paired 95% interval of 0.00952–0.01501. Its 95th-percentile forecast covered 94.93% of outcomes, up from 93.94%. It improved size forecasts on 105 of 123 dates and for 13 of 14 contracts. WLFI was the exception on both size and signed returns and also had the lowest later outcome coverage, 93.69%.

**The best average and the best stressed result came from different blends.** During the most volatile quarter of observations, defined separately for each coin using the training period, the filtered recurrent blend gained 0.00675 bp on size in June–July and 0.01394 bp in August–December. In the later high-volatility subset the broad blend lost 0.00066 bp and the tree blend lost 0.00532 bp. The broad blend gained 0.01887 bp in calm conditions. The filtered recurrent blend also beat the existing size forecast on 113 of the 123 later dates. These are the reasons to carry that simpler blend into a fresh risk-forecast test. [Scores by volatility regime](volatility-regimes.csv)

## How much the candle repair mattered

Before backfill, only 124 contract-times could be scored on November 18–26. Native exchange candles recovered all 36,288 scheduled returns. On the full later evaluation, restoring coverage reduced the existing models' measured gains over recent volatility from 0.1173 to 0.0622 bp for signed returns and from 0.2339 to 0.1488 bp for size. The missing dates had made the earlier headline results look better.

Results also varied *within* the repaired dates. The broad blend lost 0.00195 bp against the existing signed forecast and gained 0.00045 bp on size across those nine dates. The tree blend gained 0.00027 and 0.00734 bp respectively. On the stricter subset of 31,765 outcomes corroborated by native minute candles, the tree blend gained 0.00041 and 0.00348 bp. That subset check holds the corrected-input forecasts fixed and changes which outcomes count. Archived candles were assumed available at bar close when historical receipt times were unknown. The backfill supplies no missing funding, open-interest or news observations. [Repaired dates and stricter subset](november-repair.csv)

## What the other ZIP ideas contributed

| Idea tested | Conclusion within this study |
|---|---|
| Local, BTC/ETH and market-context recurrent models, sparse groups, attention, and multiscale DSP | None of these standalone models displaced the existing ensemble. The filtered recurrent model trailed it by 0.00490 bp on later signed returns, yet adding 25% of that forecast improved loss by 0.00322 bp. Its value came from information the ensemble could use in combination. |
| Self-supervised pretraining, identity, multiple strides and a second seed | Switching off pretraining improved signed loss against the same ZIP encoder by 0.01184 and 0.02165 bp. Both versions trailed the existing ensemble. The other encoder changes also failed to produce a standalone replacement. The tested schedule gives little reason to expand pretraining on this tape. |
| A pretrained forecasting model | The pinned Chronos-Bolt Tiny checkpoint lost 0.30545 bp on later signed returns and 0.24100 bp on size against the existing models. It also trailed recent volatility. This conclusion applies to the tested univariate history and quantile conversion. |
| Recurring patterns and sequences | A simple probe recovered coin identity from the original representation with 100% accuracy and explained about 85% of trailing-volatility variation. Removing coin means or retraining without coin identity produced state changes on all 123 later dates. No individual state cleared the multiple-comparison screen for matched future returns. Hard, soft, hierarchical and short-sequence forecasts supplied no stronger standalone forecast. State-based size recalibration gave small gains over the existing model, with little evidence of extra value beyond plain recalibration. |
| Depth and spread | A 338-day book archive covered December 15, 2025–November 17, 2026. Books covered all 216,974 scored observations in June–July and 404,367 of 454,133 later. Against the same tree without books, adding books improved signed loss by 0.00118 and 0.00208 bp, with both intervals spanning zero. Size loss worsened in both windows. Adding the incremental book signal to the existing model yielded no repeated gain. Snapshots entered after an assumed one-minute delay and expired after ten minutes. |
| News timing and semantics | The test used 149 distinct Federal Reserve headline times, 58 before the training cutoff. Near releases the transformer-text model trailed the same tree without news on both targets in both windows. The archive used publication time plus five minutes and one second. Historical first-seen headline versions were unavailable, and the local crypto-news feed had no fitting-period coverage. Crypto-specific news value remains unresolved. |
| Recalibration and monthly refits | A seven-day rolling correction improved size loss against the existing model by 0.00499 and 0.00394 bp. Fixed April calibration gained 0.00534 and 0.00299 bp. Monthly tree refits on the preceding 90 days trailed the static tree for both targets in both periods. |
| Transfer across instruments and venues | Holding entire coin groups out of training still beat recent volatility but trailed the full frozen model. A local Hyperliquid tree applied to BTC, ETH, SOL and XRP on Binance beat that venue's volatility benchmark in both windows. Later gains were 0.01936 bp on signed returns and 0.05502 bp on size. The transfer result concerns that local tree and those four contracts. |

## Which intrabar outcome was predictable?

The clearest secondary result was **the timing of a large move in either direction**. At the start of the bar the model assigned probabilities that price would move one trailing-volatility unit away from its starting close by minute one, two, three, four or five. Each comparator was calibrated in April to the same outcome. The probability score was cumulative Brier loss, where lower is better.

| Target | June–July gain over calibrated existing model | Aug–Dec 1 gain | Evidence across windows |
|---|---:|---:|---|
| First minute crossing the volatility threshold | 0.00235 Brier | 0.00290 Brier | Beat both controls in both periods. Intervals adjusted for five path targets stayed above zero. |
| Maximum downward excursion | 0.01099 bp | 0.01176 bp | Positive estimates in both periods. Both adjusted intervals included zero. |
| Realized volatility from minute closes | 0.00439 bp | 0.01861 bp | Positive estimates in both periods. Both adjusted intervals included zero. |
| High–low range | −0.00038 bp | 0.01471 bp | The effect changed sign. |
| Maximum upward excursion | −0.01272 bp | −0.01392 bp | The specialized model scored worse in both periods. |

The later barrier losses were 0.20156 for the specialized forecast, 0.20446 for the calibrated existing size model and 0.21632 for recent volatility. Timing was evaluated only where five distinct native minute bars reproduced the five-minute OHLCV, yielding 205,575 outcomes in the first window and 436,054 later. This resolves the first minute containing a touch. The sequence of trades inside that minute remains unknown. [Paired intervals for all five outcomes](intrabar-intervals.csv)

## What the evidence supports

**Repeated improvements are small.** Four signed-return entries and seven size entries beat both benchmarks in both windows. After accounting for the many models compared, three signed and five size entries still had positive retrospective lower bounds against the existing model in both windows. Every primary gain fell short of the registered **0.50 bp minimum useful difference**. Multiple model entries reuse the same data and components.

**The study can distinguish some signal from chance, with important limits.** In 4,999 simulations that reselected from all 48 fixed forecasts under a no-advantage assumption, the May nominee’s repeated gain was matched or exceeded 19.5% of the time for signed returns and 4.02% for size using three-day blocks. With seven-day blocks the size figure rose to 5.22%. In a separate test the filtered recurrent model was retrained from scratch. Its observed later gains over its fitted volatility control were 0.05735 bp on signed returns and 0.14209 bp on size. The largest gains across 19 shifted-label retrainings were 0.00281 and 0.00722 bp respectively. Some source, pattern and blending experiments were designed after viewing earlier diagnostics. These checks do not restore an untouched evaluation period.

**The simulated trades lost money.** With a $100 trade, entry at the next full minute’s open, 14 bp round-trip costs and a cap of 1% of minute traded notional, the broad blend averaged −18.44 bp per screened trade in June–July and −15.27 bp later. The existing model averaged −19.72 and −9.69 bp. The later comparison covered 594 screened trades for the blend and 1,006 for the existing model. Fills, queue position and live capacity remain unmeasured. [Cost, delay and size scenarios](execution-scenarios.csv)

**Next independent test.** Freeze the 75/25 move-size blend and its two comparators before observing new outcomes. Carry the high-volatility subset and upper-quantile coverage into that test. Evaluate barrier timing separately with its probability score and matched minute paths. The forward study already committed for December 2, 2026–January 30, 2027 uses the pre-existing frozen model. Evidence for the new candidates requires its own prospective comparison. Other open questions include first-seen crypto news, point-in-time listings and delistings, audio receipt times, and retraining the whole neural search inside each simulated null.

## Provenance

This document records research ledger trial 17, completed December 1, 2026. The adjacent CSVs are copies of the sealed outputs. Their stage names use `confirmation` for June–July and `reserve` for August–December 1. In the tables, `ret` denotes signed return and `risk` denotes absolute return. The machine comparison names are `stack-diverse`, `stack-filtered-gru` and `stack-tree` for the broad, filtered recurrent and tree blends respectively.

The full local archive lives under `.runtime/dsp-v3/zip-extension/` in the Centrypto checkout. Its manifest SHA-256 is `c21b173c0892bf8b8e0c80050c861f2272316446ea6883cb62af6829c6860f67`. An independent calculation reproduced all 296 published stage/target/model scores to within 0.000000002 bp. The historical candle-repair audit is under `.runtime/dsp-v3/november-gap/`.
