# Historical score definitions

The unit is one five-minute origin and one permanent instrument. A resolved upper-first event has conditional target 1 and lower-first has target 0. Binary Brier loss is the squared difference between that target and the upper-first probability. For four-class loss the targets are upper, lower, neither and ambiguous. The score is the **sum** of four squared probability errors. Neither and ambiguous enter the four-class comparison. Each arm uses the same fitted activity probabilities and the same eligible origin set. Loss units are squared probability errors.

Within each UTC day, average the common known outcomes over all scored contracts and origins. Give every contributing day equal weight. A positive paired gain means that the challenger had lower loss than its named control. Report the full-hour subset on the same terms, using an independently recorded hour-completeness flag. This subset can have a different instrument, event and volatility mix. Per-instrument and per-fold comparisons apply equal-day weights within that group. Leave-one-coin-out comparisons rebuild each daily denominator after the exclusion. Concentration reports the share of summed **absolute** daily gains on the five largest absolute-gain dates, avoiding division by a near-zero net gain.

Conditional calibration uses the common resolved-touch rows. Each row has weight one divided by its day's scored count. Calibration-in-the-large is weighted mean predicted probability minus weighted empirical upper frequency. Descriptive logistic recalibration fits a free intercept and slope against the forecast log odds with those weights. A constant forecast, a single outcome class or separation leaves the slope unidentified. Reliability bins are left-closed with fixed decimal boundaries from 0 to 1; the last bin includes 1. Bin means and observed frequencies use the original equal-day row weights. Their **day weight** sums to the number of contributing days across all bins.

The intervals are paired circular moving-block bootstrap percentiles. The draw samples synchronized UTC dates for the entire instrument panel. All arms, scores and completeness subsets use the identical draw for a given block length. There are 9,999 draws per length, evaluated in the order 3, 7 and 14 days with one PCG64 stream seeded 20261202. The statistic within a draw averages the finite daily gains. These intervals describe sensitivity on reused historical dates.

## What unknown labels could change

The primary bounds include feature-eligible, administratively mature origins. An additional published calculation permits assignments for the administratively immature rows as well. Feature-ineligible origins have no issued probability vector. Their raw count appears in the coverage tables; whole-calendar gains at those rows would require additional definitions for the forecasts and targets.

For four-class loss, compute the paired gain for each of the four possible labels of an unknown row. The minimum or maximum gains can be summed in each day with a fixed eligible denominator. For the conditional comparison, an unknown row can have either resolved label or can contribute nothing to the denominator. For a lower endpoint, compute the less favorable resolved gain for each unknown row and sort those values ascending. For every count k, add the first k gains to the known gain sum, divide by the known count plus k, and take the minimum over positive denominators. Reverse the sorting and the extremum for the upper endpoint. A date with no known resolved hit can itself drop out; apply the same optional-membership calculation to those dates when combining daily bounds.

These are sharp bounds under **arbitrary individual missing-label assignments**, conditional on the supplied forecasts, scheduling, and known labels. Physical constraints shared by overlapping paths or further source evidence may narrow the feasible set. An unavailable entry also leaves open whether the historical trading anchor was observable. The bounds quantify score sensitivity under hypothetical completion, with no claim that all missing targets could have been traded.

## Reproduce from the sealed outer tape

From the repository root, use the existing DSP environment and the files below. The checker independently evaluates multiclass loss by the vector-norm identity, compares each arm pair at daily, fold and instrument levels, and reconciles coverage and example completions against the published bounds.

The runtime file `scoring/observation_losses.parquet` holds all six losses for each scheduled origin and instrument alongside its outer fold, eligibility, outcome and full-hour flag. Undefined losses are null. The checker independently reconstructs all six columns including their null masks, enforces one observed coverage record per actual date and instrument and verifies 288 opportunities per such record.

```bash
p=reports/dsp-offline-2026-12-02/scoring
w=.runtime/dsp-v3/offline-20261202
py=.runtime/dsp-v3/full-history/cuda-venv/bin/python
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 "$py" -B "$p/test_scoring.py"
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 "$py" -B "$p/score.py" "$w/direction/predictions.parquet" "$w/scoring"
"$py" -B "$p/verify.py" "$w/direction/predictions.parquet" "$w/scoring"
"$py" -B "$p/export.py" "$w/scoring" "$p"
```
