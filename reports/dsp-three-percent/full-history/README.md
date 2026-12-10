# Training the 3% movement models on the full minute archive

More history helped the one-hour warning. Under the original warning rule, the expanded model recorded **1,886 verified hits on 18,127 alerts**. The 20-day model recorded **1,838 on 22,239 alerts**. Among alerts with known outcomes, precision rose from **10.5% to 13.8%**. That is about one correct warning in seven. A hit means the alerted coin first touched a price 3% above or below its reference in minute bars 3–60, guaranteeing at least a minute of lead. Every coin has a 60-minute cooldown. A hit can be in either direction. [Scorecard](evidence/scorecard.csv)

## What changed in training

The earlier comparison model learned the 3% task from 348,642 overlapping coin-minutes on May 1–20. We kept the same 14 coins, input definitions, shared encoder initialization, model architecture, optimizer and target. The expanded comparison fit started November 18, 2025, using 2,983,885 coin-minutes with observed follow-up through May 20, 2026. Both studies used May 21–31 to select weights and calibrate per-coin thresholds. The original 22,239 alerts, 1,838 verified hits and 4,670 unresolved outcomes were reproduced. Every outer label and eligibility flag matched the frozen archive. [Protocol](PROTOCOL.md) · [Coverage by coin](evidence/coverage.csv) · [Verification](evidence/verification.json)

After the historical comparison settings were fixed, two separate final models trained through **December 1, 2026 07:40 UTC**. The open model used **6,448,429 coin-minutes**, one pass and **4,257 updates**. The short model used **22,914,955 identifiable coin-minute/deadline pairs per pass**, four passes and **17,028 updates**. The earlier validation loss selected those pass counts. Repeated deadlines and neighboring minutes often describe the same price swing. The cutoff leaves no later market data to test these final weights. The comparisons below use weights fitted before the evaluation periods. All these dates have been examined in earlier research. [Open checkpoint](evidence/final-open.pt) · [Short checkpoint](evidence/final-short.pt)

## One-hour warnings under the May threshold rule

| Test period | Training history | Alerts issued | Verified hits | Known misses | Unknown | Hits / known |
|---|---|---:|---:|---:|---:|---:|
| June–July | 20 days | 7,167 | 607 | 5,172 | 1,388 | 10.50% |
| June–July | Expanded | 5,998 | 645 | 4,006 | 1,347 | 13.87% |
| August–Dec 1 | 20 days | 15,072 | 1,231 | 10,559 | 3,282 | 10.44% |
| August–Dec 1 | Expanded | 12,129 | 1,241 | 7,807 | 3,081 | 13.72% |

Across all issued expanded-model alerts, 10.4% are verified hits and 24.4% lack a complete outcome. With all unknowns counted first as misses and then as hits, the bounds are **10.4–34.8%** under the strict bar rule. For the 20-day model they are **8.3–29.3%**. A second-bar first touch can straddle the exact 60-second cutoff and earns no strict hit. Each arm used its own per-coin 90th-percentile score from the same May dates, so the numbers issued could differ. [Alert ledger digest](evidence/results.json) · [Coin breakdown](evidence/by-coin.csv)

### Holding the volume fixed

We also gave the expanded model the old model's exact number of alerts for every coin in each period, carrying cooldown across August 1. This uses the distribution of scores across each completed period to match workload. It measures ranking quality retrospectively.

| Period | Alerts per model | Verified hits, old → expanded | Extra hits | Known-outcome precision, old → expanded | Seven-day block interval for precision gain |
|---|---:|---:|---:|---:|---:|
| June–July | 7,167 | 607 → 662 | +55 | 10.50% → 11.65% | +0.18 to +1.88 percentage points |
| August–Dec 1 | 15,072 | 1,231 → 1,244 | +13 | 10.44% → 10.86% | −0.04 to +0.79 percentage points |

Matching volume gives **68 extra verified hits in 22,239 alerts**. The later improvement is small enough to be consistent with ordinary calendar variation. At matched volume 5,100 expanded-model alerts and 4,670 old-model alerts have unknown outcomes. The block intervals describe variability among dates for the known-outcome comparison. [Matched counts](evidence/matched-budget.csv) · [Intervals](evidence/matched-intervals.csv) · [Budget rule](BUDGET.md)

## Short deadlines

The expanded short model caught 5-minute moves on **17 vs 8** alerts in the first period and **34 vs 45** in the later period. At **10, 15 and 30 minutes**, both verified hit counts and known-outcome precision improved in both periods under the May threshold rule. At 30 minutes, precision went from **4.17% to 5.66%** early and **4.15% to 5.54%** later. On all common gradeable minutes, probability loss also improved at all four short horizons and at one hour. Only the 30-minute and one-hour gains had seven-day block intervals above zero in both periods. These forecasts measure advance movement risk. The study did not evaluate a trading policy. [Every horizon and period](evidence/scorecard.csv) · [Paired calendar-day comparisons](evidence/brier-comparisons.csv)

## Archive and reproduction

The earlier dense input tape starts November 18, 2025 00:05 UTC. The May overlap matched the newer input tape exactly. Native minutes missing before first touch censor observation, and training labels cannot consume a later partition. Before May, the validated post-two-second mark tape is unavailable. A possible decision-minute touch therefore ends observation with no positive label. The final fit rejoins paths across former split boundaries up to the market cutoff. [Source digests](evidence/sources.json) · [Parent archive instructions](../README.md)

From the recovery checkout run:

```bash
bash reports/dsp-three-percent/full-history/run.sh
```

Epoch-boundary optimizer and generator states are in `.runtime/dsp-v3/three-percent-full-history/*-progress.pt`. Running the same training command resumes the recorded pass count. That directory also holds the continuous labels, encoded inputs, per-minute advance probabilities, the primary `alerts.parquet`, and `matched-alerts.parquet` (SHA-256 `37395c799510a1850f7621e58855f1fab244f17e0f4fcd9e13fa2b15e9e96056`). The study requires both the [earlier dense tape](../../dsp-action-values/all-minutes/README.md) and the [later per-coin tape](../../dsp-per-coin-return/README.md).

To inspect an archived probability, select the model trained before June with `--stage historical` or the fitted-through-cutoff model with `--stage final`. The latter marks its archived examples as within fitting history.

```bash
.runtime/dsp-v3/full-history/cuda-venv/bin/python \
  reports/dsp-three-percent/full-history/forecast.py '2026-07-01 12:00Z' BTC --stage historical --task open
```
