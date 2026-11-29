# Nasdaq at the cash close and ETH over the next hour

**Not advanced.** The frozen replication is inconclusive under the protocol. Adding the completed Nasdaq-100 daily return worsened base execution and reduced the loss in stress. Both Nasdaq books lost money, both paired intervals included zero, and return forecasts became less accurate. This fit does not qualify for trading.

## Chronological replication

The models were fitted on November 13, 2025–February 28, 2026 UTC and frozen for March 1–November 14, 2026 UTC. The later period overlaps earlier Centrypto research. The crypto-only baseline (A) and NDX addition (B) shared all 180 later sessions, with zero exclusions. One eligible discovery session was recovered by using the November 12 prior close for warm-up. Omitting that extra row reproduces the earlier 0.3367 correlation over 71 sessions. The full discovery fit used 72 sessions (0.3247). The raw later-period correlation was −0.1116. Later forecast RMSE increased from 77.93 bps in A to 86.46 bps in B.

| Mode and arm | Fills | Wins | Net USD | Net bps per session | Net bps per trade | Max drawdown USD | Median / 90th pct. MAE bps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Base A | 164 | 53 | −7.05 | −7.84 | −8.60 | 8.97 | 23.82 / 68.67 |
| Base B | 145 | 44 | −10.05 | −11.17 | −13.86 | 12.09 | 25.04 / 66.19 |
| Stress A | 154 | 44 | −13.02 | −14.47 | −16.91 | 15.27 | 26.14 / 71.04 |
| Stress B | 127 | 34 | −10.88 | −12.09 | −17.13 | 13.22 | 25.31 / 63.38 |

The paired B−A change was **−$3.00 in base** (−3.33 bps per session, 95% block interval [−13.44, +4.03]) and **+$2.15 in stress** (+2.38 bps, interval [−1.44, +6.41]). On August 19 the base difference was −$3.67. Excluding that session changes the base difference to +$0.68. October contributed +$1.67 of the stress difference, including +$1.12 on October 29. Monthly contributions, payoff and MAE quantiles, largest dates and leave-one-day-out results are in the detailed results.

The calendar puts decisions at 16:05 ET on ordinary sessions and 13:05 ET on early closes. The historical index value comes from the just-completed exchange session. Historical NDX receipt times are unavailable, so no live availability by the decision has been established. ETH and BTC use the recorded prices of completed minute bars. [FRED Nasdaq-100 daily close](https://fred.stlouisfed.org/series/NASDAQ100/) · [Nasdaq 2025 trading calendar](https://www.nasdaqtrader.com/content/technicalsupport/2025tradingcalendar.pdf) · [Nasdaq 2026 holiday schedule](https://www.nasdaq.com/market-activity/stock-market-holiday-schedule)

A next research step would be to shadow-log the just-completed NDX close, its source timestamp and actual receipt time at each session, then prospectively replay the frozen two arms on a prespecified calendar with receipt-aware skips. The 95% win rate and 250 closes remain combined-system objectives. This specialist uses one opportunity per session and its entry gate stayed fixed.

## Reproduce and inspect

Run from the repository root in the existing WSL research environment.

```sh
study_dir=reports/portfolio-entry/autonomous-entry/payoff-exits/focused-experiments
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2
data/research/python "$study_dir/run.py" nasdaq-eth fit
data/research/python "$study_dir/run.py" nasdaq-eth evaluate
data/research/python "$study_dir/verify.py" nasdaq-eth
```

Evaluate alone to reuse the published frozen fit. Updating the shared runner for the BTC boundary fix regenerated the checkpoint hash and ledgers. All Nasdaq metrics and counts match the archived run exactly. [Original run archive](../original-run.tar.gz) Running fit and evaluate rewrites their study outputs and ledger hashes.

- [Frozen protocol](protocol.md), [execution rules](../execution.md), [fit and SHA-256 manifest](fit.json), [pinned NDX closes](ndx-closes.json)
- [Discovery results](fit-results.json) and [ledger](fit-ledger.csv.gz)
- [Later-period results](evaluate-results.json) and [ledger](evaluate-ledger.csv.gz)
- [Reconciliation](verification.json) and [verifier](../verify.py)

The local data dependencies are the ETH and BTC minute tape in `data/research/centrypto/three-month-replay/minutes.npy` and ETH funding data in `data/research/centrypto/portfolio-entry/assets/ETH.npz`. Verification rebuilt both sets of frozen predictions and repriced 210 discovery and 590 later fills across the two arms and modes. It checked both scenarios' exit times, matched session dates, funding completeness, fees, paired P&L, marked drawdown and MAE.
