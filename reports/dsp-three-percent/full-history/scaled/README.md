# Warnings for moves five times recent volatility

The 30-minute network caught **34 more verified moves in June–July and 73 more in August–December 1** than a volatility-only alarm issued equally often for each coin. It was the only deadline with more verified catches in both periods. Across the two periods that amounts to **107 additional catches on 31,361 warnings**, or one additional verified catch per 293 warnings. Most warnings did not precede a verified move of this size. [Alert scorecard](evidence/alerts.csv)

## What counted as a move

The model measures a coin's volatility over its preceding 5, 10, 15 or 30 minutes from the square root of the sum of squared one-minute log returns. At each deadline it freezes a price barrier five times that far from the last close in each direction. For example, 0.4% realized volatility over the last ten minutes sets a 2% move threshold for the next ten. A hit requires the first touch to arrive in bars 3 through the deadline. The first two bars cannot earn a verified advance catch. A missing minute before resolution leaves the outcome unknown. A missing return in the lookback prevents a forecast. [Registered rules](PROTOCOL.md)

### Results on the two historical periods

Both counts in a cell use the same alert volume per contract with a one-hour cooldown. The network used thresholds frozen in May. The comparator observes only the coin and how large its barrier is relative to recent volatility. Its count-matched settings use the distribution of scores in each completed period. Hit rates below use network alerts with a known outcome. [Per-contract results](evidence/by-coin.csv) · [Frozen-threshold and matched-workload comparisons](evidence/alerts.csv)

| Deadline | June–July issued | Network / control hits | Network hit rate | Aug–Dec 1 issued | Network / control hits | Network hit rate |
|---|---:|---:|---:|---:|---:|---:|
| 5 min | 14,058 | 1,311 / 1,305 | 10.08% | 28,987 | 2,728 / 2,731 | 9.99% |
| 10 min | 11,951 | 407 / 449 | 3.88% | 25,715 | 912 / 948 | 3.92% |
| 15 min | 10,755 | 248 / 260 | 2.66% | 23,754 | 558 / 521 | 2.63% |
| 30 min | 9,238 | 134 / 100 | 1.63% | 22,123 | 303 / 230 | 1.53% |

At 30 minutes, the network's hit-rate advantage among known alerts was **0.44 percentage points** early and **0.38 points** late. The 95% synchronized seven-day block intervals were **+0.09 to +0.84** and **+0.18 to +0.59** percentage points. The network selected somewhat easier percentage distances. Its median alert needed a 2.20% move early and 2.22% late, versus 2.47% and 2.49% for the matched comparator. An advantage for the volatility-relative target does not establish an advantage at an identical absolute distance. [Paired comparisons](evidence/comparisons.csv) · [Target widths](evidence/alerts.csv)

Among *all* eligible minutes the median barriers were approximately 0.93–0.96%, 1.44–1.48%, 1.84–1.89% and 2.75–2.82% at the four deadlines. The model improved the probability score on all gradeable minutes in every period and deadline. At five minutes the network and matched control each caught approximately one move per ten gradeable warnings. The ten-minute model lost verified catches in both periods. The direction of the fifteen-minute count difference changed between periods. [All eligible opportunities](evidence/opportunities.csv) · [Daily scores](evidence/daily.csv)

**Missing prices matter.** At 30 minutes, 1,028 network alerts early and 2,276 late had unknown outcomes. Allowing every unknown to miss or hit gives network success bounds of 1.45–12.58% early and 1.37–11.66% late across all issued warnings. The corresponding bounds for the matched comparator are 1.08–10.36% and 1.04–10.35%. These bounds overlap. The calendar intervals above quantify sampling variation among known outcomes. For the November 28 06:11 UTC WLFI example, gaps in the preceding minute closes prevented all four new forecasts. No barrier or probability was inferred for it. [Coverage](evidence/coverage.csv) · [Bounds](evidence/alerts.csv)

## Fitting and reproduction

Both stages fine-tuned the shared per-coin and peer encoder on all 14 contracts, with a separate output per deadline. The earlier fit used 2,786,105 distinct coin-minutes with at least one identified label before May 21. May 21–31 validation selected pass four. This checkpoint generated both retrospective test periods. The final model refitted on 6,064,712 distinct coin-minutes, covering 22,057,105 known coin-minute/deadline outcomes per pass, through December 1, 2026 07:40 UTC exclusive. It completed four passes and 17,028 updates. The archive begins November 18, 2025 00:05 UTC. The study measures movement warnings. It does not assess direction, fills or trading returns. [Evaluation checkpoint](evidence/historical.json) · [Full-history checkpoint](evidence/final.json)

From the recovery checkout, use the archived inputs in the [parent study](../README.md) and its CUDA Python environment.

```bash
bash reports/dsp-three-percent/full-history/scaled/run.sh
.runtime/dsp-v3/full-history/cuda-venv/bin/python \
  reports/dsp-three-percent/full-history/scaled/scaled_forecast.py \
  '2026-11-28 06:11Z' WLFI --stage historical
```

The default inspection stage loads the full-history checkpoint. Use the historical stage for evaluation. The runner verifies input digests, rebuilds widths and labels, resumes training at completed epoch boundaries, scores both historical periods and checks the outputs. Runtime arrays, per-alert records, archived historical probabilities and optimizer progress are under `.runtime/dsp-v3/five-times-period-vol/`. The report retains both checkpoints. [Input hashes](evidence/sources.json) · [Forecast and ledger hashes](evidence/results.json) · [Independent verification](evidence/verification.json)
