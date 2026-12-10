# Volatility for the 5× movement warning

The trailing-hour blend estimated future native volatility more accurately in all four horizons and both historical periods. Retraining did **not** establish a five-minute trading advantage. Neither period produced a qualifying five-minute trade at the previously used 20% or 30% confidence cutoff. The two-sided strategy tied cash exactly.

## What changed in the forecast

For each coin, the network still answers whether price will first reach a specified distance in either direction between minute three and the deadline. The four deadlines are 5, 10, 15 and 30 minutes. At each decision we freeze the distance from the last observed close. A jump in the first two minutes is too early to earn advance credit. Missing evidence before the first touch can leave the outcome unknown.

The old five-minute estimate used just five one-minute returns. Five quiet closes could therefore make both the warning target and the stop on a hypothetical trade extremely small. The selected replacement estimates the variance twice, once from the most recent five minutes and once from the preceding hour scaled to five minutes. It averages those two variances, then takes the square root. The other deadlines use the same rule with their own horizon. The latest full short window and at least 45 valid one-minute returns in the trailing hour must be present. The estimate can still contract in a sustained quiet market. [Frozen protocol](PROTOCOL.md)

### Measuring subsequent native volatility

April selected the blend of close-to-close returns from three alternatives. Each candidate faced the same future squared minute returns on the same eligible clocks. The primary loss, QLIKE, particularly penalizes a forecast that assigns tiny variance to an interval that goes on to be active. A fourth, incumbent arm provides the original comparison. The table shows the secondary metric, mean absolute error in volatility, in basis points. A basis point is 0.01 percentage points.

| Forecast horizon | June–July original → selected | August–Dec 1 original → selected |
|---|---:|---:|
| 5 minutes | 12.35 → 10.79 | 11.59 → 10.22 |
| 10 minutes | 14.63 → 13.06 | 13.83 → 12.45 |
| 15 minutes | 16.32 → 14.86 | 15.51 → 14.26 |
| 30 minutes | 19.97 → 19.07 | 19.27 → 18.50 |

The selected estimator also beat the incumbent on the primary loss in all eight comparisons. The high–low blend achieved an even smaller absolute error at 5, 10 and 15 minutes in both periods, but scored worse on the prespecified primary loss. The choice of metric matters. [All estimates, scores and counts](evidence/volatility-comparison.csv) · [Daily scores](evidence/volatility-daily.csv) · [April selection](evidence/choice.json)

## What the network learned

The following comparisons give the same number of alerts to each arm for every coin in each period, with an hour between alerts on the same coin. Each row scores the same revised 5× movement definition. The last column uses the archived original network to rank the same eligible clocks. This tests its ranking on the revised target; its old probabilities referred to a different barrier. The budget matching uses each completed period's scores. [Results by coin](evidence/matched-by-coin.csv)

| Period | Horizon | Alerts per arm | New network hits | Simple volatility alarm hits | Original network hits |
|---|---:|---:|---:|---:|---:|
| June–July | 5 min | 12,805 | 144 | 124 | 146 |
| August–Dec 1 | 5 min | 29,427 | 230 | 241 | 239 |
| June–July | 10 min | 12,009 | 110 | 93 | 118 |
| August–Dec 1 | 10 min | 27,788 | 247 | 166 | 213 |
| June–July | 15 min | 11,416 | 110 | 87 | 109 |
| August–Dec 1 | 15 min | 26,565 | 244 | 184 | 237 |
| June–July | 30 min | 10,020 | 86 | 75 | 89 |
| August–Dec 1 | 30 min | 24,231 | 242 | 190 | 232 |

At five minutes the new network caught 20 more verified moves than the simple alarm early and 11 fewer late. The original network ranked slightly more verified five-minute moves at the same burden in both periods. At 10, 15 and 30 minutes the new network caught more than the simple alarm in both periods. Only the 15-minute network exceeded both comparators twice, by just one and seven catches against the original network. These are counts of verified warnings. In the five-minute comparison alone, the new network had 1,031 unknown outcomes early and 1,812 late, against 941 and 1,721 for the simple alarm. Full-outcome rankings remain uncertain.

The new warning probabilities improved slightly over the simple alarm on the full gradeable population at every horizon. At five minutes the equal-day Brier improvements were 0.00000871 and 0.00000594. Their synchronized seven-day block intervals were positive. These intervals describe probability loss among known outcomes. [Daily scores and intervals](evidence/brier.csv)

In plain terms, a timely five-minute move that large occurred on **0.54%** of gradeable coin-minutes early and **0.53%** late (5,410/998,532 and 10,976/2,066,597). Among the network's ordinary May-threshold warnings, those rates rose to **1.22%** and **0.83%** (144/11,775 and 229/27,615). This is a rare event even after the model selects its warnings. The ordinary warning ledger includes eligible minutes where the previous model lacked a score. Restricting the clock pool for the three-arm comparison above also changes when the cooldown starts. [All opportunities](evidence/coverage.csv) · [Issued alerts](evidence/alerts.csv)

## What happened to the tiny stop

On November 17 at 21:29 UTC the old LIT warning assigned 21.2% to a timely move of 0.264%. Its 1× stop was 0.0527% and its 4× take-profit was 0.211%. Using just the information available at that same minute, the new model set a 1.427% warning distance, a hypothetical 0.2854% stop and a 1.142% take-profit. It estimated a 1.19% chance of the new timely movement. It skipped the trade. [LIT replay](evidence/lit.json)

All five subsequent native bars were present. From the 2.8453 USDC reference close, LIT rose as much as 0.956% and fell as much as 0.028%. It stayed inside the new 1.427% barrier throughout the five minutes. [Observed LIT path summary](evidence/lit-outcome.json)

The stop widened on **all 2,041** earlier five-minute warnings at ≥20% confidence. Holding those warning clocks fixed, the median stop rose from **0.0346% to 0.1099%** early and **0.0272% to 0.0929%** late. At 2.5 bp slippage per side, the number where an unchanged next print could already trip both stops fell from **922 to 170**. This describes bracket geometry on the previous warnings. [Same-clock stop comparison](evidence/same-warning-widths.csv)

The actual trading test used the retrained probabilities, the May issuance thresholds, the one-hour cooldown and the original 20% and 30% filters. Both cutoffs issued **zero qualifying five-minute alerts** in both periods. At either 2.5 or 5 bp slippage per side that gives zero trades, zero fees or funding, zero unresolved executions, **0.00 USDC** net and **0.00%** return on 2,500 USDC. The original 20% rule lost 86.65 and 258.14 USDC on identified executions at base slippage. Its remaining executions were unresolved. The new method avoids those trades; it supplies no evidence that wider stops make the trades profitable. [New return scorecard](evidence/trading.csv) · [Original replay](../paired-trades/README.md)

Before any cooldown or issuance filter, the highest five-minute score was **5.43%** on 1,053,774 eligible coin-minutes early and **6.48%** on 2,158,024 late. The 20% threshold was never reached. [Raw and issued confidence by horizon](evidence/confidence-range.csv)

The chronological evaluation fit used 2,757,911 coin-minutes with 9,961,724 known horizon labels per pass. Validation selected the third of four passes, at 6,210 updates. The separate full-history refit trained for three passes and 12,771 updates on 6,008,276 coin-minutes and 21,981,485 known horizon labels per pass. [Evaluation checkpoint](evidence/historical.json) · [Full-history checkpoint](evidence/final.json)

## Reproduce the study

Run the following from the Centrypto Recovery checkout. For a second checkout, copy the exact paths listed under `inputs` in the [original scaled study manifest](../evidence/sources.json) from `/srv/centrypto-checkpoint` on the `Centrypto-Recovery` WSL distribution. Keep their paths relative to the repository root and verify their SHA-256 digests. The checksummed encoder is included in Git. For the common-clock comparisons, also restore `.runtime/dsp-v3/five-times-period-vol/historical-probabilities.npy` and `.runtime/dsp-v3/five-times-period-vol/alerts.parquet`, both listed in the [original forecast and ledger receipt](../evidence/results.json), and `.runtime/dsp-v3/five-times-period-vol/width.npy`, listed under `derived` in the original manifest. Restore `.runtime/dsp-v3/movement-trade-clock/source-catalog.json` for execution-source lookup. The replay's [native print recovery notes](../../../../dsp-warning-breakout/RECOVERY.md) describe the trade archives used when alerts qualify. The saved study had no qualifying new submissions.

```bash
bash reports/dsp-three-percent/full-history/scaled/range-study/run.sh
.runtime/dsp-v3/full-history/cuda-venv/bin/python \
  reports/dsp-three-percent/full-history/scaled/range-study/forecast.py \
  '2026-11-17 21:29Z' LIT --stage historical
```

Both test periods are exposed historical dates. April selected the estimator, data before May 21 fitted the evaluation weights, and May 21–31 selected the training pass and froze the per-coin alert thresholds. The separate full-archive checkpoint includes the test dates and is for subsequent research. It contributes no test predictions. The runner retains completed training passes for resumption. The per-minute widths, outcomes and probabilities, alert ledger and execution records are under `.runtime/dsp-v3/range-volatility-retrain/`. [Verified input lineage](evidence/sources.json)

Verification covered 672 independently calculated volatility widths, future-price perturbation and missing-window fixtures, partition maturity, four checkpoint replays, 112 equal-budget comparisons and eight cash-account rows. [Regression checks](evidence/checks.json) · [Code, checkpoints and runtime hashes](evidence/manifest.json)
