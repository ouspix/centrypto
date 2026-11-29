# BTC regulatory-news onsets and the next 30 minutes

**Not advanced.** The portfolio comparison is inconclusive under the frozen rule. The only positive full-tape difference was one base fill outside a news window. The event-only replay had no fills in either arm or scenario, and the discovery uptrend lift did not replicate. There is no basis to advance the original binary tag as an entry signal.

## Chronological replication

The models were fitted on November 13, 2025–February 28, 2026 UTC and frozen for March 1–November 14, 2026 UTC. The later period overlaps earlier Centrypto research. The original discovery method reproduced 157 priced and matched onsets across 75 dates and +5.01 percentage points of subsequent uptrend probability. The later 207 matched onsets across 130 dates showed **−3.00 pp**, with adjusted Pearson −0.0092 and a block interval [−0.0241, +0.0052]. Adding a hypothetical 15-minute processing delay changes the later estimate to +2.16 pp on 206 matched onsets. Its adjusted coefficient still straddles zero and was only +0.0018. In discovery this same sensitivity was −1.51 pp. The delay test shifts archive availability for the trend association. Trading replays use recorded arrival plus the stated entry delays.

Both models used 27,565 of 27,646 discovery rows. Of the exclusions, 75 lacked a complete outcome path and six crossed the split. Both used 64,382 of 64,607 later rows. All 225 exclusions lacked a complete outcome path. No discovery opportunities cleared the cost gate. Neither arm traded any of the 207 later onsets, whether restricted to event replay or run continuously. On later onsets, the news model forecast +3.37 to +10.30 bps before costs.

| Mode and arm | Fills | Wins | Net USD | Net bps per opportunity | Net bps per trade | Max drawdown USD | Median MAE bps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Base A | 1 | 1 | +0.2172 | +0.000675 | +43.43 | 0.3538 | 31.94 |
| Base B | 2 | 2 | +0.6422 | +0.001995 | +64.22 | 0.3977 | 19.01 |
| Stress A | 0 | 0 | 0.0000 | 0.000000 | — | 0.0000 | — |
| Stress B | 0 | 0 | 0.0000 | 0.000000 | — | 0.0000 | — |

B−A was **+$0.4250 in base** (+0.00132 bps per opportunity, 95% UTC-day block interval [0, +0.00401]) and **$0 in stress**. All of the difference came from March 23 at 11:40:05 UTC, when the onset and active flags were both zero. On that row, the forecasts changed from −10.95 to −11.03 bps. The small change crossed the base cost gate for a short. Monthly contributions, distributions and event books are in the detailed results. One and two wins are insufficient to characterize the win rate. The 95% win rate and 250 closes remain combined-system objectives.

## What the original tag captures

- The January 1 onset included a CFTC leadership appointment and the appointee's prior role in Bitcoin futures oversight. This is regulatory context with no measured direction in the tag. [Cointelegraph article](https://cointelegraph.com/news/cftc-division-director-who-made-bitcoin-futures-possible-returns-as-chief-of-staff)
- The February 12 onset included a local alert about callers demanding payment in Bitcoin. Its connection to law enforcement is real, with no change to Bitcoin policy. [ABC57 article](https://abc57.com/news/buchanan-police-warn-of-scam-phone-calls-asking-for-bitcoin-to-resolve-warrants)
- The December 16 onset included a false match. The archived headline uses “BTC” and the description covers Botswana telecoms and mobile-number portability. The live page was inaccessible, so this example rests on the archived text. [Mmegi article](https://mmegi.bw/features/btc-sets-sights-on-market-growth/news)
- Other archived matches included ETF filings discussed alongside fund outflows and market commentary attributing price changes to “regulatory uncertainty.” These mix related products, commentary and policy. The historic tag was kept as written.

The archive records publication and availability separately. Across the 209 story IDs attached to the 207 later onsets, publication-to-archive latency had a median of 2.22 minutes and a 90th percentile of 62.38 minutes. The raw discovery cohort had 158 onset rows and 163 distinct story IDs. A previously unseen ID can still repeat an already public development or represent syndicated coverage, and counts here describe nonoverlapping tag onsets rather than proven unique policy events. The archive does not record end-to-end live decision processing latency.

## Reproduce and inspect

Run from the repository root in the existing WSL research environment.

```sh
study_dir=reports/portfolio-entry/autonomous-entry/payoff-exits/focused-experiments
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2
data/research/python "$study_dir/run.py" btc-regulatory fit
data/research/python "$study_dir/run.py" btc-regulatory evaluate
data/research/python "$study_dir/verify.py" btc-regulatory
```

Evaluate alone to reuse the published frozen fit. Running fit and evaluate rewrites their study outputs and ledger hashes.

- [Frozen protocol](protocol.md), [execution rules](../execution.md), [fit and SHA-256 manifest](fit.json)
- [Discovery results and archived article examples](fit-results.json) and [ledger](fit-ledger.csv.gz)
- [Later-period results](evaluate-results.json) and [ledger](evaluate-ledger.csv.gz)
- [Onset rejection ledger](evaluate-onsets.csv), [reconciliation](verification.json) and [verifier](../verify.py)

Local data dependencies under `data/research/centrypto` are `three-month-replay/minutes.npy`, `portfolio-entry/assets/BTC.npz`, the `portfolio-entry/autonomous-entry` decision and market arrays and `portfolio-entry/news-timing/stories.jsonl.gz` and `batches.npy`. Verification rebuilt both models' forecasts, matched onset/availability timestamps, and repriced all three later fills across the replay books.

## Boundary correction

Both period starts now retain the 30 preceding minutes when calculating prior trend. The discovery and evaluation cohorts each gained six rows. All original fills, prices, trade counts, wins, drawdown and net dollars reconciled exactly. Every one of the 207 later onsets had rejection code `edge` in both arms and scenarios, in both the continuous and event-only replays. The earlier implementation and outputs are preserved together. [Original run archive](../original-run.tar.gz)
