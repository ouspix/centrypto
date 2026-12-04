# Centrypto historical replay using Binance price paths

The [historical follow-up](FOLLOWUP.md) extends this scenario to the remaining eligible studies and reports changes against the original results.

**Treating Binance and Hyperliquid price moves as identical fills all 83,915 missing outcomes for the mature frozen forecasts.** The signed-return adjustment still narrowly improves the combined directional probability score. It performs worse than the instrument prior on the inferred outcomes alone. The result is a sensitivity test on previously examined history. It provides no evidence of a trading benefit.

## Frozen directional forecasts

All variants use the original probability forecasts across 14 contracts, from May through November 2026. A forecast is issued on a five-minute grid and predicts the first barrier touched in the following hour. Only the missing price path changes. Each inferred minute uses official Binance USD-M futures for the same underlying, scaled using the last jointly observed close that was available by the inferred minute's close. Observed Hyperliquid candles, the original 619,283 identified labels and the original model inputs are preserved. The run excludes 900 immature forecast rows and 158,750 feature-ineligible rows. [Protocol](PROTOCOL.md) · [Coverage](evidence/coverage.csv) · [Binance public archive specifications](https://github.com/binance/binance-public-data/blob/master/README.md)

| Outcome treatment | Newly classified paths | Still unknown | Instrument prior Brier | Adjusted Brier | Gain |
| --- | ---: | ---: | ---: | ---: | ---: |
| Historical evidence as recorded | 0 | 83,915 | 0.24986088 | 0.24982051 | +0.00004038 |
| Binance parity | 83,915 | 0 | 0.24987934 | 0.24984840 | +0.00003094 |
| Withhold proxies that conflict with locked native five-minute OHLC | 67,860 | 16,055 | 0.24989923 | 0.24987053 | +0.00002870 |

Gain equals prior loss minus adjusted loss, with each UTC day weighted equally. The main result includes 310,338 upper-first or lower-first outcomes, of which 27,213 are inferred. On those inferred side outcomes the gain was **−0.00013580**. Across all four known outcome classes, the combined parity gain was **+0.00001779**, versus **+0.00002313** in the original result. Both parity checks leave the combined edge slightly positive and weaker. [Scores for all arms and populations](evidence/scores.csv) · [Outcome counts by contract](evidence/by-contract.csv)

## How close were the venues?

When both venues independently resolve to a side, they give different first-touch sides on **1,479 of 275,947** joint rows, or **0.54%**. The requested parity scenario uses 113,375 distinct inferred instrument-minutes. All 4,183 bins with both an inferred minute and a locked native five-minute OHLC disagree with that aggregate at the exact candle validation tolerance. The strict comparison withholds those bins. Outside those bins, inferred candles have no locked native aggregate check. These discrepancies qualify the parity assumption, and the scenario does not resolve the sign on unobserved native prices without that assumption. [Observed venue comparison](evidence/observed-venue-disagreements.csv) · [Proxy coverage](evidence/proxy-minute-coverage.csv) · [Previous native-data bounds](../dsp-program-closeout/AGGREGATE_ADDENDUM.md)

## August TRUMP and other records

The same rule prices the missing August 23 TRUMP short at a proxy 08:20 UTC exit of 2.509286. The $50 v2 short contributes +0.4160 USDC after the original costs, bringing the frozen candidate's later-period net to **−66.60 USDC** in this scenario. The existing trade archives provide no observed native exit in that minute. Cash valuations across the frozen controls are included separately. Price candles provide no historical receiver clock for the Fed audio study. [Scenario cash](evidence/trump-execution-cash.csv) · [Original execution evidence](../dsp-offline-2026-12-02/economics/README.md) · [Audio study](../dsp-program-closeout/README.md#4-actual-audio-and-prior-economic-results)

## Reproduction

Run `bash reports/dsp-binance-parity/run.sh` from the repository root with the archived sources restored. The verifier compares all mature probability rows against the frozen tape, recomputes every reported score, and checks prior-only anchors and aggregate rejection with fixtures. The runtime keeps the complete comparison and reconstructed prices separate from archived Hyperliquid data. [Verification results](evidence/verification.txt) · [Recovery](RECOVERY.md) · [Artifact manifest](ARTIFACTS.json)
