# What the five-minute DSP study established

**December 2, 2026, 21:48 UTC.** Keep the existing forecast and sizing policy. The strongest historical result was a small improvement in forecasting the size of the next five-minute move. It fell short of the study’s usefulness threshold, and using it to size positions lost more money than constant sizing at the same exposure. The historical analysis is complete. The registered live evaluation of the candidate has yet to score its first forecast.

## What improved in the historical data?

Across 14 crypto perpetuals, the best size candidate combined 75% of the existing forecast with 25% of a recurrent model that reads price activity at several time scales. On 216,974 scored contract-times in June–July, it reduced average quantile loss by **0.01171 bp** versus the existing model. On 454,133 in August–December 1, the reduction was **0.01217 bp**, or **0.247%** of the existing loss. In that later period it also beat the recent-volatility benchmark by **0.16098 bp**. These numbers measure forecast error. The registered usefulness threshold was **0.50 bp**, and both historical periods had already been examined when the candidate was selected. [Forecast comparisons](../dsp-continuation-2026-12-02/evidence/selected-size-diagnostics.csv) · [Evaluation dates and data](../dsp-five-minute-2026-12-01/README.md)

The one-hour directional tree gave less accurate probabilities than the simple instrument-specific prior. On later resolved touches its side Brier score was **0.25292**, versus **0.24999** for the prior. Lower is better. That result applies to this tree and target. The proposed test of adding a small signed-return adjustment to the prior remains untrained. For the separate five-minute timing forecast, the endpoint report now shows both raw accuracy and the conservative score that withholds favorable credit for uncertain first-minute delivery. In a regression fixture, raw gain was **+0.005** while the conservative gain was **−0.005**. A negative conservative score alone cannot establish worse raw accuracy. [Directional results](../dsp-continuation-2026-12-02/evidence/pilot-scores.csv) · [Deferred test](../dsp-measurement-2026-12-02/DIRECTION.md) · [Timing erratum](../dsp-measurement-2026-12-02/endpoint/README.md)

## Did better size forecasts improve simulated trading?

The candidate lost more than the constant-size control in **all three historical windows** when both were compared at the candidate’s total resolved entry exposure. The matched control is scaled retrospectively. The executable constant control was calibrated in May. All amounts below are simulated USDC after costs. [Accounting definitions and controls](../dsp-measurement-2026-12-02/economics/README.md)

| Historical window | Candidate net | Constant net at matched exposure |
|---|---:|---:|
| May | −5.27 | −3.91 |
| June–July | −76.95 | −71.13 |
| August–December 1 | −66.78 | −63.50 |

The candidate’s later minute-close drawdown was smaller on the 1,017 resolved positions, **92.37** versus **95.77**. Seven other submissions lacked an entry price, and one known entry lacked an exit. Full portfolio equity and drawdown therefore remain unknown. Separately, repricing the disputed 141 trades as linear contracts produced **+34.42** gross, **12.71** in fees and **26.82** in slippage, for **−5.106385** net using unrounded amounts. [Unresolved submissions](../dsp-measurement-2026-12-02/economics/unresolved.csv) · [141-trade reconciliation](../dsp-measurement-2026-12-02/economics/reconciliation.json)

## What remains open?

| Run-in observation through 21:48 UTC | Result |
|---|---|
| All five-minute origins whose 55-second deadline had passed | 108 on time out of 264. The ledger records 156 misses. |
| From the first on-time forecast after GPU recovery, 18:15–21:45 UTC inclusive | 29 on time out of 43. The upstream forecast ledger also records a miss at each of the 14 missed origins. |
| Latest on-time batch | The 21:45 forecast was durably available 11.978 seconds after the boundary. |

GPU recovery restored issuance. The later misses mean the run-in still gives limited assurance about full-calendar coverage. The counts above measure availability only. The 57-day scored window begins **December 3, 2026 at 00:00 UTC** and ends **January 29, 2027 at 00:00 UTC**. The final report is due **February 1** after the settlement grace period. The older December 2–January 30 forward study has its own ledger and endpoint. [Timestamped run-in counts and upstream cross-check](run-in.json) · [Registered endpoint and coverage rules](../dsp-measurement-2026-12-02/endpoint/README.md)

There is little justification for committing to a longer follow-up on the same question. Using 183 archived development dates, the precision study tested two procedures at 57, 180 and 365 days. None met its requirements. Even at one year, the alternative’s half-width was **0.0350 bp** against a **0.010 bp** target. Only **33.34%** of one-year calendars qualified in the scenario where outages were more likely on difficult days. Let the registered study finish on schedule, report its effect and coverage even if inconclusive, and investigate missed upstream issues before allocating another experiment. [Design protocol and simulation results](../dsp-measurement-2026-12-02/design/README.md)
