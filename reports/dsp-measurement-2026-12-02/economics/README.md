# Frozen economic diagnostics · December 2, 2026

**The size forecast still loses to constant sizing at equal entry exposure in each historical window.** Its later drawdown is modestly smaller on the 1,017 resolved positions. Eight more submissions have uncertain outcomes, so the complete portfolio’s later drawdown and terminal equity are unknown. All amounts below are simulated USDC. The December 1 archive period called `reserve` in the files was already examined during development.

## From opportunity to accounted cash

| Version 2 sizing period (UTC) | Scheduled contract-times | Active | Directional signal | Submitted | Known entries | Resolved exits | Reduced before outcomes | Reduced among scored |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| May | 124,278 | 112,282 | 187 | 165 | 165 | 165 | 42/165 (25.5%) | 42/165 |
| June–July | 245,238 | 220,521 | 685 | 549 | 549 | 549 | 344/549 (62.7%) | 344/549 |
| August–December 1 | 492,492 | 458,396 | 1,179 | 1,025 | 1,018 | 1,017 | 732/1,025 (71.4%) | 727/1,017 |

All six frozen arms share each period’s signal, funding exclusion, and capacity check. The cash arm retains an eligible intention at zero notional. In the later period all 127 WLFI and all 191 TRUMP submissions were reduced, compared with 31/135 for LIT and 43/154 for VVV. The threshold is the one registered in May. Counts and fractions for every contract, including those with no signals, are available for both sizing versions. [Per-contract reduction counts](reductions-by-contract.csv) · [Daily opportunity counts](candidate-calendar.csv)

Seven later version 2 submissions had no recorded entry price. Together their candidate intentions were $500. One additional $50 candidate entry had no exit price. Its known entry fee and slippage total $0.035. Those charges are present in the known-cash ledger. Subsequent liquidation, carry, funding, risk capacity and terminal exposure cannot be inferred. August 23 is the first affected date. Of the 123 dates in this window, 46 had zero new nonzero candidate intentions, but only 18 of those also had an identifiable full book. The accumulated equity is unidentified on 101 dates. The complete-case subset has zero missing intermediate marks across all three historical windows. [Unresolved intentions and observed marks](unresolved.csv) · [Calendar](candidate-calendar.csv)

## Frozen control and retrospective matching

The registered constant allocates **$87.272727 per eligible submission**, fixed in May. The full-size $100 arm is registered too. An additional always-$50 reference is descriptive. Existing-size and recent-volatility forecasts each implement the registered halving rule using their own thresholds. Version 1, including its original constant arm, has its own entries in the results.

| Window | Candidate net | Frozen constant net | Constant net matched after evaluation | Candidate cash / MTM drawdown | Matched constant cash / MTM drawdown | Candidate / matched daily downside RMS |
|---|---:|---:|---:|---:|---:|---:|
| May | −5.27 | −3.91 | −3.91 | 14.23 / 14.60 | 14.15 / 14.47 | 1.24 / 1.08 |
| June–July | −76.95 | −90.40 | −71.13 | 78.02 / 79.12 | 72.13 / 72.94 | 3.51 / 3.69 |
| August–December 1 | −66.78 | −86.25 | −63.50 | 92.15 / 92.37 | 95.76 / 95.77 | 2.36 / 2.45 |

Each period and version uses the candidate’s **sum of entry notionals on resolved submissions** divided by the comparator’s corresponding sum. The diagnostic applies this single factor to each intended size, quantity, fee, slippage payment, mark and risk-budget contribution. It recomputes the entire cash and marked curve, drawdowns and daily downside. For the later v2 constant the factor was 0.736285. There is no exposure-matched cash arm because its denominator is zero. The factors use realized evaluation coverage and were unavailable before the period.

At $65,350 matched later resolved-entry exposure, the candidate turned over $130,720.00 and the normalized constant $130,726.76. The $6.76 residual arises from different quantities and exit notionals. Candidate versus matched constant peak marked gross exposure was $454.88 versus $584.59 and cumulative baseline-80th-percentile risk budget was $955.55 versus $1,007.63. These risk budgets sum predicted-move allowances across entries. They do not measure expected loss. The matched existing and recent-volatility arms lost $67.06 and $68.18. Cash returned zero. Across the two historical versions, no normalized intention exceeded $100, the recorded 1% prior-minute participation limit or the $1,400 concurrent entry-notional envelope. Unknown exits prevent verifying ongoing capacity for an actual portfolio. [All controls, normalization factors and risk metrics](risk-comparison.csv)

## Cash, marks and the older execution comparisons

The cash ledger charges entry fees (4.5 bp) and modeled slippage (2.5 bp in the sizing comparison) on entry notional at origin +1 minute. For a known exit at origin +5 minutes it credits side × quantity × (exit − entry) and charges exit fees and slippage on exit notional. Funding on the planned hold is zero because the frozen admission rule excludes crossings. The cash curve represents derivatives cash-flow changes from zero. It has no assumed account deposit or reinvestment. The MTM curve adds the signed price movement of known open lots at entry and each subsequent native minute close. Marks are valuation proxies, with no executable depth, queue, liquidation model, intraminute drawdown or measured historical delivery time. Missing marks invalidate that timestamp’s aggregate. Daily downside is the RMS of negative daily cash-flow changes across every UTC date with mature scheduled opportunities, including zero-change dates.

Each event file row contains entry/exit turnover, known fees/slippage/funding, cash flow, gross realized gains, marked gross and signed net exposure and unresolved counts. Complete-case columns condition on observing both entry and exit, including at the earlier points of their curve. Separate columns retain known components from incomplete positions and blank unidentified portfolio totals. The daily file distinguishes positive evidence of zero intentions, missing observations, partial dates and future dates. Absence of new intentions cannot clear an earlier unknown position. No valuation silently carries a prior price.

The independent linear cash bridge for the 141 screened trades produced gross **+$34.421984**, fees **−$12.705547**, slippage **−$26.822822**, funding **$0** and net **−$5.106385**. The previously reported +$0.110665 is reproduced by exponentiating signed log returns. We recomputed all **108** historical-combined and **16** common-submission scenario summaries from the read-only existing DuckDB, including independent gross, turnover-based charges and net. Every excluded scenario row reconciles to exactly one recorded state. The old combined screen uses future path/volume availability. Its distinct pre-outcome signal counts remain visible. In the later eight-arm common-submission factorial, there were 865 submissions, three missing entry prices and one missing fixed exit or four missing shifted exits. The retrospective positive latency cell has no role in the frozen sizing comparison. [Scenario waterfall](scenario-waterfall.csv) · [141-trade reconciliation](reconciliation.json)

## Prospective scope at the backup

At **16:55:41 UTC on December 2**, zero study origins had matured. All 57 planned study dates are present and pending. Both run-in sizing versions had 2,870 matured contract opportunities through the cutoff. The observers acknowledged decisions for 1,106 contract opportunities, with no eligible sizing submissions. The remaining 1,764 slots lacked an on-time acknowledged intention. The acknowledged book had no funded positions. Full-schedule counterfactual results remain unknown on the incomplete date. Run-in is excluded from prospective study scores. The prospective diagnostic can value recorded partial endpoint prices and counts any priced path that lacks a final registered policy label separately. It never writes to the observer ledgers or selects a policy.

## Reproduction

From the repository root, use the CUDA study Python (CPU suffices for these reads). The command requires the installed research environment with pandas, NumPy and DuckDB, the pinned source files, the historical source paths in the manifest, and consistent SQLite backups. Keep the two observer backups at the same paths used at capture, or point the command at a restored copy. Run later diagnostics in a separate report/runtime destination to preserve this dated snapshot.

```bash
P=.runtime/dsp-v3/full-history/cuda-venv/bin/python
D=reports/dsp-measurement-2026-12-02/economics
R=.runtime/dsp-v3/measurement-20261202
PYTHONDONTWRITEBYTECODE=1 "$P" "$D/test_economics.py" -v
PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 \
  "$P" "$D/economic_audit.py" --snapshot "$R/snapshots/20261202T165541Z" --as-of 2026-12-02T16:55:41Z
```

[Input paths, sizes and SHA-256 digests](inputs.json) · [All per-arm daily curves](../../../.runtime/dsp-v3/measurement-20261202/economics/calendar.csv.gz) · [Minute cash and MTM curves](../../../.runtime/dsp-v3/measurement-20261202/economics/event-curves.parquet) · [Regression fixtures](test_economics.py)

## Updating the prospective economics

From the repository root, the endpoint timer can capture the live observers through SQLite's backup API and publish the prospective-only diagnostics with this command.

```bash
.runtime/dsp-v3/full-history/cuda-venv/bin/python -B reports/dsp-measurement-2026-12-02/economics/prospective_report.py --require-final --output .runtime/dsp-v3/measurement-20261202/endpoint/economics-final
```

Final publication opens at 2027-02-01 00:05 UTC after the frozen study and its settlement grace. The command writes the absolute filename of the resulting `manifest.json` to stdout. The manifest records the reporting cutoff, backup receipts, source digests and SHA-256 of every output. A final timer retry verifies the published report and returns its manifest. Choose a fresh directory within the dated measurement runtime for an interim report. The compact CSVs and full event and calendar curves are published together. This entry point reads the frozen commitment, the v2 registration and prospective observer backups and requires no historical archive.

To reproduce a preliminary cut, supply a backup directory containing the receipts produced by `operations/backup.py`. The time defaults to the earliest of the two backup starts. An optional `--as-of` takes an ISO timestamp with an explicit UTC offset at or before that cutoff.

```bash
.runtime/dsp-v3/full-history/cuda-venv/bin/python -B reports/dsp-measurement-2026-12-02/economics/prospective_report.py --snapshot .runtime/dsp-v3/measurement-20261202/snapshots/20261202T170756Z --output .runtime/dsp-v3/measurement-20261202/economics/reproduced-170756
```

The 17:07 UTC smoke run produced 2,898 matured run-in slots and zero submissions per version. The 57-day study remained pending. A separate synthetic final-stage test runs one priced trade per version, checks its cash flows and verifies deadline enforcement, protected destinations and final-publication retries. [Verified live snapshot manifest](../../../.runtime/dsp-v3/measurement-20261202/economics/verified-live-only-170756/manifest.json) · [Prospective report tests](test_prospective_report.py)
