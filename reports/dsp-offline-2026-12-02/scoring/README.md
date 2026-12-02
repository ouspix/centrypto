# Historical directional forecast results

The two signed-return coefficients lowered equal-day conditional Brier loss from **0.249860884 to 0.249820506** on the 283,125 resolved touches. That gain of **0.000040378** is a **0.0162%** reduction in the instrument prior’s loss. Its sign survived every monthly fold on the available labels and each single-instrument exclusion. The high-volatility group lost accuracy, and the missing-label range admits a reversal. The evidence supports a small descriptive increment for observed outcomes on these previously examined dates. It leaves the sign of the improvement across all forecastable mature opportunities unresolved.

## What entered the comparison

From May through November 2026 the fourteen Hyperliquid perpetuals had **862,848** scheduled five-minute opportunities on **214 UTC dates**. Of these, 704,098 (81.60%) met the feature requirements and 158,750 lacked eligible features. Among forecastable opportunities 900 crossed a partition maturity boundary. Of the 703,198 mature opportunities, 619,283 (88.07%) had an identifiable four-class outcome. There were 142,131 upper-first, 140,994 lower-first, 336,114 neither and 44 ties in the minute of the first touch. Missing entries accounted for 7,171 and unresolved minute gaps for 76,744. A further 10,474 resolved outcomes had a proven first touch before the end of an incomplete hour. Coverage differed substantially by instrument. Of 61,632 scheduled opportunities per instrument, SOL yielded 59,567 identified four-class outcomes and WLFI yielded 6,080. [Coverage by instrument](coverage_by_coin.csv) · [Coverage by month](coverage_by_fold.csv)

## Scores and sensitivity

The neutral arm gives an upper-first probability of 0.5 conditional on a resolved hit. The prior arm uses only the instrument’s resolved fitting history. The adjustment adds the two signed-return features. Every arm shares the same activity head. Positive gains mean smaller Brier loss.

| Population and score | Scored rows | Neutral loss | Prior loss | Adjusted loss | Adjusted gain vs prior | Adjusted gain vs neutral |
|---|---:|---:|---:|---:|---:|---:|
| Available, conditional | 283,125 | 0.250000000 | 0.249860884 | 0.249820506 | +0.000040378 | +0.000179494 |
| Complete hour, conditional | 272,651 | 0.250000000 | 0.249870862 | 0.249827508 | +0.000043354 | +0.000172492 |
| Available, four-class | 619,283 | 0.582052888 | 0.582015325 | 0.581992195 | +0.000023130 | +0.000060693 |
| Complete hour, four-class | 608,809 | 0.577398947 | 0.577369012 | 0.577345114 | +0.000023898 | +0.000053833 |

The available conditional comparison favored the adjustment on 126/214 days and the four-class comparison on 130/214. Removing the five dates with the largest absolute conditional gains left a gain of +0.000037464. Those five contributed 8.98% of total absolute daily gain. Removing any one instrument kept the conditional gain between +0.000036 and +0.000049. [All comparisons](comparisons.csv) · [Daily gains and counts](paired_daily.csv) · [Day concentration](concentration.csv) · [Single-instrument exclusions](leave_one_coin_out.csv)

| Month | Available conditional gain vs prior | Complete-hour conditional gain vs prior |
|---|---:|---:|
| May | +0.00008137 | +0.00008510 |
| June | +0.00000880 | +0.00002009 |
| July | +0.00003311 | +0.00003611 |
| August | +0.00008731 | +0.00009242 |
| September | +0.00001265 | +0.00001195 |
| October | +0.00005183 | +0.00005703 |
| November | +0.00000451 | −0.00000247 |

Ten of fourteen instrument-level conditional gains were positive. XMR (−0.00008392), LIT (−0.00006084), NEAR (−0.00004032) and HYPE (−0.00002963) worsened. In the high-volatility group the available conditional gain was **−0.00008474** on 49,577 resolved touches. In lower volatility it was **+0.00004680** on 233,548. Four-class gains were +0.00001503 and +0.00002930, respectively. The high-volatility group had 131,318 known four-class outcomes from 145,365 eligible forecasts, the lower group 487,965 from 558,733. Full-hour conditional gains also differed in sign across the two groups. Each group uses its own equal-day denominator. [Instrument, fold and volatility results](primary_by_fold_coin_vol.csv) · [Volatility coverage](coverage_by_volatility.csv)

## Calibration and uncertainty

On available resolved touches, the adjusted probability underestimated the upper frequency by 0.001442 on an equal-day basis. Its descriptive logistic intercept was 0.01036 and slope 0.65159, compared with 0.01088 and 0.61502 for the prior. Both probability ranges were narrow. All adjusted probabilities fell into two of the ten fixed bins. In [0.4, 0.5), 156,471 predictions averaged 0.48731 and realized 0.49043. In [0.5, 0.6), 126,654 predictions averaged 0.52301 and realized 0.52238. On complete hours the adjusted bias was −0.002470 and slope 0.64032. The neutral arm’s constant probability leaves the joint intercept/slope fit unidentified. [Calibration](calibration.csv) · [Fixed bins with counts](reliability.csv)

| Synchronized calendar block | Available conditional gain vs prior, middle 95% of draws | Available four-class gain vs prior, middle 95% of draws |
|---|---:|---:|
| 3 days | +0.00001035 to +0.00006957 | +0.00000861 to +0.00003745 |
| 7 days | +0.00001440 to +0.00006740 | +0.00001076 to +0.00003624 |
| 14 days | +0.00001595 to +0.00006584 | +0.00001130 to +0.00003546 |

These are 9,999 descriptive resamples per length on reused historical dates. For gains against neutral, all three corresponding intervals span zero. The primary seven-day result answers how much the mix of observed dates matters. An independent calculation addresses which outcomes could occupy missing rows. Across the 83,915 mature eligible unknowns, arbitrary assignment of both missing resolved membership and side allows **−0.00038705 to +0.00045305** in conditional gain versus prior; the four-class range is **−0.00019675 to +0.00023741**. Including 900 administratively immature forecasts widens those ranges to [−0.00039055, +0.00045687] and [−0.00019851, +0.00023929]. The 158,750 feature-ineligible rows have no defined forecast to score. Overlapping future paths can constrain feasible simultaneous assignments. [Block intervals](uncertainty.csv) · [Missing-outcome bounds](missing_bounds.csv) · [Methods and reproducible commands](METHOD.md)

The independent checker reconstructed all 5,177,088 individual loss cells including their null masks, verified all 2,996 unique date/instrument denominator records, and reproduced each daily gain to within 5.1 × 10⁻¹⁵. Six targeted fixture tests passed. The retained per-opportunity losses are in `.runtime/dsp-v3/offline-20261202/scoring/observation_losses.parquet`, keyed by permanent instrument and UTC origin. [Verification receipt](verification.json) · [Fixture results](fixture-tests.txt)
