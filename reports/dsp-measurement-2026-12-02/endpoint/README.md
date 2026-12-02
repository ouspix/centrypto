# Timing erratum and fixed-endpoint report

The December 2 evaluator can label a negative conservative timing statistic “loss of predictive accuracy.” That label overstates what the comparison measures. This overlay reports **failed conservative delivery-timing criterion** and gives the raw Brier score and gain separately. It retains the original frozen forecast report in full so both interpretations can be audited. The pre-existing December 2–January 30 forward experiment has its own ledger, commitments and endpoint. This package covers the December 3–January 29 size and timing studies, trials 18 and 19. [Frozen evaluator, lines 24–33 and 60–68](../../dsp-continuation-2026-12-02/src/evaluate.py) · [Registered commitment](../../dsp-continuation-2026-12-02/evidence/commitment.json)

For each complete five-minute path, raw gain is comparator Brier loss minus candidate Brier loss. A first-minute touch could occur before durable forecast availability. The frozen rule applies `min(raw_gain, 0)` on those paths and uses the raw gain everywhere else. Every clipped gain is at most its raw counterpart. Averaging over the same contracts and dates preserves that ordering. A negative lower bound is therefore compatible with better, equal or worse raw accuracy. The ratio of mean gain to daily standard deviation need not have the same ordering either. The overlay labels the sign of the raw difference descriptively and makes no new significance claim about raw deterioration.

| Fixed-endpoint evidence | Interpretation |
|---|---|
| Positive registered conservative gate passes | Preserve “predictive replication within simulated class.” The comparison concerns whether and when either barrier is touched. Minute OHLC does not establish exact event order versus delivery or identify a trade direction. |
| Negative conservative statistic crosses the registered negative cutoff | Report failure of the conservative delivery-timing criterion. Inspect the separate raw mean to describe score direction. |
| Precision, calibration, calendar or coverage is insufficient | Preserve the corresponding inconclusive status and show observable coverage and effect sizes. |
| Before the scheduled endpoint | Return pending. Forecast scores, rankings, interim effects and success declarations are withheld. |

**Regression evidence.** A synthetic 57-day ledger has 8,208 first-minute observations with raw gain +0.020 and 8,208 other observations with raw gain −0.010. The daily groups have slightly different counts, yielding a nonzero sample daily standard deviation. The raw mean is +0.005, the clipped mean is −0.005 and the frozen statistic is −144. The pinned evaluator emitted the disputed diagnosis. The overlay reports the conservative failure and lower raw candidate Brier loss. A companion fixture with a passing positive conservative statistic retains the frozen positive verdict. These are software fixtures. [Compact fixture results](fixture-evidence.json) · [Tests](test_endpoint.py)

## Reading the endpoint

- `comparisons` contains six ordered 57-day vectors aligned with `dates_utc`. Size compares the 75/25 candidate with the incumbent, recent volatility and April recalibration. Timing compares the reconstructed tree's raw Brier score with both the existing-size April CDF and the volatility-only CDF. The conservative timing vector uses only the existing-size comparator and has its own entry. Only size versus incumbent and clipped timing versus existing-size have a registered gate.
- The package reports mean daily gain in score units, sample daily SD, mean divided by that SD, the frozen critical value and the product of critical value and daily SD. The product is descriptive. It is expressed in the original score units. Its magnitude uses daily dispersion and carries no general confidence-coverage guarantee. If a day is missing, its value is null and the full-calendar statistic and margin are unavailable. Available-day means are explicitly labeled. Zero SD gives an undefined standardized statistic.
- Each date and instrument has separate counts for expected and recorded schedule, on-time origin, missing on-time forecast row, known abstention, eligibility, available size endpoint, complete path, partial-only endpoint, missing outcomes and first-minute hit. Missing paths do not erase size endpoints. A full label supersedes its earlier partial endpoint, matching the frozen evaluator. The positive gate requires the original timing, issuance, coverage, nonconstant 57-day series and calibration conditions. Inference is limited to the seven simulated noise processes. Failures to reject leave small effects unresolved under low power.
- `candidate_specific_size` reports fraction at or below each arm's own q50/q80/q95, the mean levels, and mean q95−q50 width in log-return basis points for every arm. Equal-date and pooled results are labeled separately. `raw_arm_scores` retains every arm's raw pinball or cumulative Brier loss. Forecasting-loss gains do not measure cash returns. The historical 0.50 bp usefulness criterion failed, and the prospective registration supplies no new decision-level usefulness margin. Economic results remain a separate descriptive analysis.

## Operating the overlay

The CLI uses Python 3.11+ standard library and SQLite `mode=ro` with a read transaction. Use a consistent ledger snapshot or the live read-only path. It reads the pinned commitment and verifies the inference-rule hash. The current wall clock determines eligibility. Final reporting opens February 1, 2027 at 00:05 UTC after the study window and its grace period. The existing timer runs at 00:07:45 UTC and must finish producing its original `FINAL.json` before the mature overlay runs. If that artifact is missing or its reported statistics disagree with the ledger, the CLI exits with an error. Re-run after the original evaluator finishes or use its exact ledger snapshot to resolve a disagreement. Its input stopping rules, timing target, origin, model, protected files and research ledger are unchanged. [Frozen report timer](../../dsp-continuation-2026-12-02/units/centrypto-dsp-continuation-report.timer) · [Overlay source](report.py)

Run from the checkout root. The command with no `--output` prints JSON to standard output. The path below writes a separate diagnostic artifact.

```bash
P=reports/dsp-measurement-2026-12-02/endpoint
R=.runtime/dsp-v3/measurement-20261202/endpoint
python3 -B "$P/report.py" --ledger .runtime/dsp-v3/continuation-20261202/shadow.sqlite3 \
    --frozen-final .runtime/dsp-v3/continuation-20261202/FINAL.json \
    --output "$R/report.json"
```

The test suite invokes the actual frozen evaluator on disposable SQLite ledgers. It supplies its own clock to exercise the endpoint without waiting for February. The final CLI integration fixture uses the real 14-contract registration and checks both input hashes before and after the read-only run. To regenerate full examples choose a fresh destination.

```bash
export PYTHONPATH=.runtime/dsp-v3/forward-60d/software/src:.runtime/dsp-v3/forward-60d/software/examples
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2
PY=.runtime/dsp-v3/full-history/cuda-venv/bin/python
"$PY" "$P/test_endpoint.py"
"$PY" "$P/test_endpoint.py" --examples "$R/fixtures-replay"
```
