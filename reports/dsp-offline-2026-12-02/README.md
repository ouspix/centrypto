# What the historical replay established

**The two signed-return features added a small amount of directional information on observable paths. Their value across all forecastable hours remains uncertain, and this experiment establishes no trading profit.** Across 14 Hyperliquid perpetuals and 214 UTC dates, the adjustment lowered conditional side Brier loss from **0.249861 to 0.249821**. That is a **0.016%** reduction in the prior’s loss. All seven monthly comparisons favored the adjustment on available outcomes. November reversed slightly when restricted to complete hours. The previously examined market history makes this a retrospective result. The investigation ends with the prescribed model comparison. [Sealed protocol](direction/PROTOCOL.md) · [Directional results and calibration](scoring/README.md) · [Search history](direction/search-ledger.json)

## The forecast

Every five minutes, the model asks which price barrier the contract will touch first in the following hour. Each contract starts from its own historical upper-first frequency, smoothed with five observations on each side. Two shared coefficients then adjust that probability using the last five- and fifteen-minute signed returns. All contracts train together. A common model estimates the probability of a unique touch, neither barrier, or both barriers in the first touching minute. The three arms use exactly the same activity forecast and opportunities. These are probabilities of price events measured from a historical minute-open proxy. [Original directional specification](../dsp-measurement-2026-12-02/DIRECTION.md) · [Fit and replay implementation](direction/walk.py)

| Forecast on observed outer outcomes | Neutral 50/50 | Instrument prior | Prior + signed returns |
|---|---:|---:|---:|
| Conditional side Brier, 283,125 unique resolved touches | 0.250000 | 0.249861 | **0.249821** |
| Four-class Brier, 619,283 identified outcomes | 0.582053 | 0.582015 | **0.581992** |

Lower loss is better. Each UTC date carries equal weight after pooling its observed contract-times. Relative to the prior, the median absolute adjustment on forecastable rows was **0.146 percentage points**. The 99th percentile was **1.072 percentage points**. Its average upper-first forecast was 0.144 percentage points below the realized frequency on scored days. Calibration slope improved from **0.615 to 0.652**; the realized frequencies varied less than the fitted probabilities. Reliability bins are fixed at ten-percentage-point intervals. [Calibration](scoring/calibration.csv) · [Bin counts and realized frequencies](scoring/reliability.csv)

## Each monthly test

For May, fitting ended before April 1 and April selected the one shrinkage multiplier. Each subsequent fold moved both cutoffs ahead by one month. The forecast pipeline was stored before outer prediction. Each month independently selected the full multiplier of 1 in its preceding inner month. The bounds on coefficients were ±0.10. Estimated five-minute coefficients ranged from 0.00526 to 0.00617, and fifteen-minute coefficients from 0.00927 to 0.01153, in log odds per standardized unit. The table gives prior loss minus adjusted loss. [Coefficients, inner losses and fitting counts by fold](direction/folds.csv)

| Outer month in 2026 | Resolved touches | Side gain, available | Side gain, complete hours |
|---|---:|---:|---:|
| May | 39,053 | +0.00008138 | +0.00008510 |
| June | 39,928 | +0.00000880 | +0.00002009 |
| July | 36,682 | +0.00003311 | +0.00003611 |
| August | 40,416 | +0.00008731 | +0.00009242 |
| September | 43,759 | +0.00001265 | +0.00001196 |
| October | 42,758 | +0.00005183 | +0.00005703 |
| November | 40,529 | +0.00000451 | −0.00000247 |
| **Equal-day aggregate** | **283,125** | **+0.00004038** | **+0.00004335** |

The adjustment improved the available side score on 126 dates and worsened it on 88. Ten contracts improved. HYPE, LIT, NEAR and XMR worsened. Removing any one contract left the overall gain positive. Removing the five largest absolute-gain dates left a gain of +0.00003746. The adjustment performed worse in the prespecified high-volatility group (−0.00008474 on 207 contributing dates) and better in the lower-volatility group (+0.00004680 on 214). Each group uses its own equally weighted available days. No asset or volatility filter was selected on these results. [Instrument and volatility comparisons](scoring/primary_by_fold_coin_vol.csv) · [Daily gains](scoring/paired_daily.csv) · [Concentration](scoring/concentration.csv)

## Where the result can change

The calendar had **862,848** scheduled contract-times. Missing or late candles and missing return histories prevented 158,750 forecasts. All three arms produced probabilities for the other **704,098**. A further 900 forecastable labels crossed a monthly maturity boundary. On the remaining 703,198 opportunities, outcomes comprised 142,131 upper-first, 140,994 lower-first, 336,114 neither and 44 ambiguous. **83,915** remained unknown, including 7,171 without an entry candle and 76,744 with a gap before resolution. The raw-age and mask arrays, the non-forecastable rows and the administrative exclusions are retained. [Source coverage](data/README.md) · [Fold waterfall](scoring/coverage_by_fold.csv)

An early touch needed only its observed prefix. A “neither” outcome needed all 60 minutes. There were 10,474 resolved touches with a later gap. Requiring all 60 minutes retained **272,651** resolved sides. It gave a similar average gain but changes which paths enter the comparison. The native-minute risk set records entries, first events, pre-resolution gaps and later gaps. [Minute-by-minute risk set](direction/risk-set.csv) · [Coverage by contract](scoring/coverage_by_coin.csv)

The 95% descriptive interval for the primary gain under synchronized seven-day resampling was **+0.00001440 to +0.00006740**. Three- and fourteen-day blocks also gave positive intervals. These blocks keep instruments and nearby origins together. A different question is what the missing paths could have done. Allowing each unknown outcome to be either side, neither or ambiguous, with uncertain membership in the conditional population, gave **−0.00038705 to +0.00045305** on the mature forecastable calendar. Four-class bounds were **−0.00019675 to +0.00023741**. Missingness can reverse the result. The block intervals describe repeated sampling of observed historical days and do not resolve missing labels or earlier adaptive research. [Block-length results](scoring/uncertainty.csv) · [Missing-outcome bounds](scoring/missing_bounds.csv) · [Estimands](scoring/METHOD.md)

## What can be valued

The historical five-minute sizing policy is a **different experiment**. The seven November execution cases now have verified entries, intermediate marks and exits. Three independent trade archives agreed on 212 August TRUMP trades and zero trades in the last two minutes of the specified window. An exchange-issued native five-minute exit candle could not be recovered for that date. Its last mark and 08:20 exit remain unknown. November 20, 23 and 26 gained identifiable local cash flows. **Zero additional cumulative equity dates** became identifiable. August 23 through December 1 inclusive, 101 dates, still inherit the unpriced exit. Original forecasts and original results are preserved alongside a separate outcome/valuation tape. Forecast inputs use their original vintage. [Eight-case recovery and equity results](economics/README.md) · [Exact date-by-date accounting](economics/date-identification.csv)

| Historical v2 net, USDC on priced submissions | Candidate | Actual constant-size control | Constant at matched exposure, retrospective |
|---|---:|---:|---:|
| May | −5.27 | −3.91 | −3.91 |
| June–July | −76.95 | −90.40 | −71.13 |
| August–December 1 | −67.02 | −86.56 | −63.78 |

For the later interval the candidate and matched control each had 65,850 USDC of resolved entry exposure. The candidate lost 3.24 USDC more. Its resolved-position minute-close drawdown was 92.60 USDC versus 96.07 USDC. The actual constant control deployed a different total exposure. Full later-period portfolio P&L and drawdown remain unidentified. These historical valuations use assumed execution costs and archived trades or candle proxies. [Cash, exposure and marked-equity comparisons](economics/risk-comparison.csv)

For the one-hour direction forecast, the barrier has a 28 bp floor and scales with recent volatility. Event probabilities alone do not supply quantities, executable fills, timeout returns or an expected payoff after the 14 bp modeled round-trip charge and settled funding. No one-hour trading rule was searched or evaluated. The offline accounting tests cover hourly settlements and exact entry/exit notionals. [Replay and funding checks](replay/README.md)

## Records and reproduction

The research-only services were stopped and their triggers disabled at **22:40:28 UTC on December 2**. The trials are recorded as **stopped by user scope change** with their original registrations, allocations and records preserved. Shared ingestion and both PostgreSQL listeners were checked after shutdown. All performance reported here uses historical market data. [Retirement records](operations/README.md)

The build reproduced all 1,257,446 observed five-minute signed returns from time-eligible candles. Replaying all seven saved pipelines returned identical outer probabilities. A second fit from the source data in an independent directory reproduced all seven models, the forecast tape, and the opportunity ledger byte for byte. Independent scoring verified 5,177,088 individual loss entries, including unknowns, and 2,996 instrument-days. The source archive, recovery downloads and runtime results have verified second copies on G:. The commands run on CPU without a market feed. [Reproduction and recovery](RECOVERY.md) · [Archive checks](evidence/archive-checks.json) · [Frozen replay](evidence/frozen-replay.json) · [Independent score check](scoring/verification.json) · [Refit digests](evidence/refit.json) · [18 regression checks](evidence/test-run.txt)
