# Centrypto historical Binance parity follow-up

Completing eligible Hyperliquid price paths with matched Binance futures **strengthened the one-hour realized-volatility tree against the HAR-style linear model and preserved five-minute barrier timing**. Five-minute close-return blends retained small average gains and generally lost on the inferred rows alone. The fixed sizing policy still lost money after costs. These studies reuse previously examined history.

## Forecast results before and after the inferred prices

Gains are equal-UTC-day reductions in forecast loss against the listed comparator. Positive favors the candidate. Keep Brier and pinball in their separate units.

| Fixed comparison | Original gain | Binance parity gain | Aggregate-checked gain |
| --- | ---: | ---: | ---: |
| One-hour realized-volatility tree vs HAR-style linear, bp | +0.372 | **+0.886** | +0.885 |
| One-hour realized-volatility tree vs recent volatility, bp | +0.898 | **+0.902** | +0.906 |
| Long adverse excursion tree vs recent volatility, bp | +0.311 | +0.318 | +0.319 |
| 15-minute endpoint tree vs recent volatility, bp | +0.054 | +0.058 | +0.059 |
| 60-minute endpoint tree vs recent volatility, bp | +0.122 | +0.119 | +0.119 |
| 240-minute endpoint tree vs recent volatility, bp | +0.548 | +0.495 | +0.481 |
| One-hour side adjustment vs identically calibrated prior, Brier | +0.00002770 | +0.00002239 | +0.00001990 |
| Five-minute timing vs calibrated incumbent, June–July, Brier | +0.002348 | +0.002501 | +0.002501 |
| Five-minute timing vs calibrated incumbent, August–December 1, Brier | +0.002896 | +0.002925 | +0.002942 |
| Five-minute 75/25 size blend vs incumbent, later window, bp | +0.01217 | +0.01183 | +0.01183 |
| Five-minute diverse signed blend vs incumbent, later window, bp | +0.00395 | +0.00378 | +0.00378 |

The hour-risk comparison increased from **620,568 to 790,781** scored outcomes. Tree gains against HAR were positive in every outer month, with a synchronized seven-day interval of **+0.797 to +0.981 bp** on parity paths. HAR's own gain against recent volatility fell from +0.526 to +0.016 bp. The larger tree–HAR gap primarily reflects poorer HAR performance on the added outcomes. On those outcomes alone the tree gained +2.564 bp against HAR. Against recent volatility the tree's advantage barely moved. [Frozen scores](followup-evidence/frozen-scores.csv) · [Every fold](followup-evidence/frozen-folds.csv) · [3/7/14-day diagnostics](followup-evidence/frozen-blocks.csv)

The timing study added **14,946** and **22,312** paths in its two periods. Its gains against the calibrated incumbent on inferred paths alone were +0.00433 and +0.00365 Brier. In the later period the 75/25 size blend lost **0.02851 bp** to the incumbent on 4,263 inferred close outcomes, although its combined result stayed positive. The close-forecast blend gains remain below the original 0.50 bp usefulness threshold. The calibrated directional increment is small and the seven-day interval spans zero. [Five-minute original and inferred cohorts](followup-evidence/five-folds.csv) · [Four-class and raw direction](README.md)

## Representation, modalities, and gates

- The flow value effect stayed around **+0.0014 bp** versus the matching mask/age arm. The joint feature model still lost to the price/activity core, and the added prices did not change the stored flow, books, derivatives or external features. Fixed and learned filtering lost to the raw encoder with both seeds. Simple peer context improved on the raw GRU, while both seeds' peer summary still lost to the cheap core. Attention versus the summary depended on the seed. [Matched ablations](followup-evidence/frozen-scores.csv)
- The continuous hour-risk correction gained +0.0417 bp against the calibrated tree, with a seven-day interval from −0.1027 to +0.1597 bp. Current-state and ordered-transition forecasts trailed the continuous model by 0.159 and 0.155 bp. Ordering lost 0.0050 bp to the order-destroyed control. The atlas remains descriptive. [Atlas checks](followup-evidence/frozen-scores.csv)
- The April supervised gate went from 71,799 to 106,598 outcomes. Seed 17 moved from −0.0115 to **−0.0547 bp** against the frozen tree. Seed 71 moved from −0.1246 to **−0.2629 bp**. Both missed the +0.05 bp hurdle. Revised self-supervised pretraining, learned tokens, and another foundation-model comparison remain gated by these results and the discretization result. [April gate](followup-evidence/april-gate.csv)
- The four separately labeled synthetic null worlds gave **+0.338–0.360 bp** against recent volatility. The four planted counterparts gave **+0.630–0.670 bp**. This repeats the original complete fitting procedure and shows that a gain can survive in the conditional null by design. Four pairs provide a sensitivity check with 0.20 Monte Carlo resolution. [Synthetic diagnostics](followup-evidence/synthetic-rv-summary.csv) · [Null protocol](FOLLOWUP_NULL.md)

## Native Binance transport and execution

A separate native Binance test scored **736,848** outcomes over 183 days across all 14 contracts. The frozen Hyperliquid tree beat Binance's HAR-style baseline by **0.370 bp** (seven-day interval +0.276 to +0.474) and recent volatility by 1.083 bp. It gained **0.023 bp** against a Binance-fitted tree, with an interval spanning −0.020 to +0.071. The original four-contract transport comparison over the same dates favored local fitting by 0.133 bp. A four-only rerun with the same April start as the expanded sample still favored the local tree by 0.109 bp. Pooling contracts changes the local control as well as the evaluation population. In the high-volatility subset the local tree led by 0.093 bp. [Transport comparisons](followup-evidence/venue-expanded-comparison.csv) · [Coverage by contract and fold](followup-evidence/venue-expanded-coverage.csv) · [Contract, fold and regime slices](followup-evidence/venue-slices.csv)

Pricing the last unresolved TRUMP exit under the parity assumption gives the existing hour-risk sizing rule **−142.07 USDC**, versus **−135.21 USDC** for constant sizing at the same **103,763.71 USDC** of total entry exposure. The tree trailed matched constant sizing in all four existing cost, delay and capacity scenarios. Its portfolio cash path is now defined on the 100 previously unidentified dates in this scenario. The native execution record still lacks that exit, and the scenario supplies no fill or queue evidence. The earlier five-minute v2 sizing rule remains negative at −66.60 USDC under the same proxy. [All fixed execution comparisons](followup-evidence/economics.csv) · [Original August price evidence](README.md#august-trump-and-other-records)

## Scope and reproducibility

The main replay alters outcome prices only, using the last synchronized observed pair to scale Binance's missing minute paths. The original forecasts and eligibility rules remain fixed. The December 1 intrabar runner reproduces the original five price-target fits and calibrations to verify the archived scores before rescoring. In April, the two deterministic supervised models train on their original pre-April labels. The aggregate-checked scenario withholds inferred minutes that disagree with a locked native five-minute candle. None of these assumptions supplies first-seen news, Fed audio receiver clocks, historical book depth, settled funding, a contemporaneous contract roster, or the execution of the fixed strategy. These gaps retain their previous dispositions. [Sealed follow-up protocol](FOLLOWUP_PROTOCOL.md) · [What was gated or blocked](../dsp-program-closeout/STATUS.md) · [Verification](followup-evidence/verification.txt)

Use `bash reports/dsp-binance-parity/run-followup.sh` with the archived prerequisites. [Recovery and digest checks](RECOVERY.md#follow-up-experiments)
