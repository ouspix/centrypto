# Does the ordered short gate select better opportunities?

**The available evidence remains insufficient.** The final checkpoint beat the constant short book by $247.17 in base and $164.19 in stress on the reused August–November period. Earlier reconstructions admitted every eligible short and exactly matched the constant book. Random thinning sometimes beat the final gate, every paired comparison interval included zero, and the final gate carried substantially less notional over time than the random books. The results establish a promising historical observation with substantial period and execution dependence.

## Chronological results

All books start in cash. The early checkpoints reproduced the original training recipe, and all 250 minibatch losses in each fit matched the archived values exactly. The final checkpoint was scored only from August 22 onward. Each fold uses the same entry-to-valuation buffer and common-horizon liquidation across arms. Every period is retrospective. The assembled decision tape ends on November 22 at 21:20:05 UTC. The saved news-batch tape ends November 21 at 23:49 UTC. The separate archive showed later trade observations for BTC on November 27, but those few days lack a rebuilt as-of ordered history and news tape. They also lack a long enough observation window to resolve the repeatability question. There is no independent validation in the report.

| Evaluation through valuation | Scenario | Gate / constant net USD | Gate / constant max drawdown USD | Gate / constant closes | Gate / constant win rate |
| --- | --- | ---: | ---: | ---: | ---: |
| Mar 1–May 1, teacher | Base | −200.24 / −200.24 | 243.62 / 243.62 | 371 / 371 | 37.5% / 37.5% |
| Mar 1–May 1, teacher | Stress | −19.54 / −19.54 | 122.61 / 122.61 | 375 / 375 | 41.6% / 41.6% |
| May 1–Aug 22, development | Base | −207.28 / −207.28 | 305.60 / 305.60 | 1,373 / 1,373 | 41.1% / 41.1% |
| May 1–Aug 22, development | Stress | −164.89 / −164.89 | 340.58 / 340.58 | 1,252 / 1,252 | 41.0% / 41.0% |
| Aug 22–Nov 22, final | Base | +248.50 / +1.33 | 171.38 / 383.71 | 725 / 1,218 | 45.4% / 42.5% |
| Aug 22–Nov 22, final | Stress | +133.28 / −30.91 | 240.08 / 361.88 | 659 / 1,192 | 44.6% / 41.4% |

The final gate admitted 4,312 of 290,667 proposals before portfolio limits. In the earlier folds it admitted all 88,074 and all 223,018. The final gate's average win/loss was +$7.26/−$5.40 in base and +$7.22/−$5.45 in stress. The constant control returned +$4.80/−$3.55 and +$4.81/−$3.45. Median holding time fell from 4.18 to 1.65 hours in base and from 4.13 to 1.67 hours in stress. All final closes were natural. The 95% after-cost win floor remains unmet in both modes, despite positive net and at least 250 closes. [Teacher](teacher.json) · [Development](development.json) · [Final](final.json)

## Random admission and exposure

The original positive-score admission rate was 100% on the pre-evaluation calibration folds. That makes its Bernoulli control identical to constant entry. Before the final replay, the protocol added two sparse rates derived from the earlier fills. On the final period they were 0.542% and 2.167%, with 24 fixed seeds per rate. Base and stress use the same draws.

| Final control | Scenario | Median closes | Median average gross USD | Median net USD | Across-seed net range USD | Gate minus control mean USD, paired 95% interval |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Constant | Base | 1,218 | 805.70 | +1.33 | — | +247.17 [−152.28, +643.08] |
| Constant | Stress | 1,192 | 783.01 | −30.91 | — | +164.19 [−218.99, +564.32] |
| Random 0.542% | Base | 542 | 689.65 | +183.44 | +43.23 to +312.20 | +68.95 [−286.27, +440.13] |
| Random 0.542% | Stress | 527 | 678.41 | +97.07 | −0.74 to +309.07 | −3.92 [−301.94, +333.84] |
| Random 2.167% | Base | 788.5 | 787.92 | +149.34 | −120.38 to +309.40 | +102.94 [−276.56, +500.04] |
| Random 2.167% | Stress | 758.5 | 775.28 | +97.42 | −166.29 to +357.16 | +41.66 [−305.79, +433.71] |

The gate beat 16 and 19 of 24 seeds in base and 13 and 15 in stress. Its average marked gross was $228.90 base and $206.54 stress, with $510,315 and $460,458 in marked notional-hours. The constant book carried $1.796 million and $1.746 million notional-hours. The median random books carried $1.54–$1.76 million in base and $1.51–$1.73 million in stress. The two random panels bracket the gate's realized final close counts, while their capital-time exposure remains substantially higher. The gate turned over $108,251 base and $98,461 stress in submitted notional across filled trades. This comparison accounts for shared capital and changing admissions. It cannot fully separate the effect of shorter holding times and lower occupied capital from the gate's selection of particular entries.

Monthly marked gate P&L for August through November was −$0.71, −$32.31, +$97.30 and +$184.22 in base, and +$18.22, −$156.19, +$109.43 and +$161.82 in stress. LIT, STRK and XMR contributed $170.34 of base net. VVV and STRK contributed $128.47 of stress net. The largest absolute gate day was September 23 in base (+$66.44) and October 8 in stress (+$74.48). The paired intervals use common seven-day blocks of marked daily P&L and measure historical variation across overlapping positions. Base and stress share the same market history. [All books, seed distributions, asset and day contributions](final.json)

## Missing paths and native pricing

All trades remain in the headline. In the final gate books, 74 base positions and 62 stress positions had unresolved candle gaps after checking the local capture. Their recorded net was −$43.49 and −$3.33. Across the two books there were 20 recovered flat, zero-volume position-minutes and zero recovered positive-volume position-minutes. The candidate had no missing funding hours and no stale cutoff quotes under the simulator's pricing convention. The constant control had eight and 11 missing funding-price hours with known settlement rates but missing historical price inputs.

The available mark snapshots started November 16. The later candidate gaps fell in a snapshot outage from November 20 at 22:08 UTC to November 21 at 08:19 UTC. The missing oracle settlement hours predate the snapshots. The archive supplied no matching native mark or oracle observation at the required times. Flat zero-volume trade candles identify no-trade minutes under the trade source. Mark-price triggers may still move in those minutes.

| Final gate | Recorded net USD | Conditional fixed-fill range USD |
| --- | ---: | ---: |
| Base | +248.50 | −68.45 to +786.75 |
| Stress | +133.28 | −163.76 to +545.27 |

The ranges allow either bracket to have been touched first inside an unresolved gap, with execution at that barrier, scenario slippage, and recorded carry through the hypothetical exit. They also include the recorded outcome. They are sums of per-position extremes conditional on the original fills and quantities. They carry no probability and do not bound executions with arbitrary price gaps or revised portfolio admissions. Keeping all original trades makes clear that the unresolved positions did not contribute positive net as a group, while plausible conditional changes can still erase the book's profit. The audit independently repriced 10,536 gate and constant fills and reconciled totals for 150,014 fills across the full comparison. [Execution audit](execution-audit.json) · [Per-position audit](execution-audit.jsonl.gz) · [Mark and oracle search](mark-capture-check.json)

## Checkpoint and rules

The archived checkpoint is `ordered-neural.pt` with SHA-256 `0ea9c07a4e58ac8a5bfc0f5769a873d0807866672c9d0d1d1cb9e5571b8229f4`. It contains a value network that scores the same supplied exits the portfolio executes. Its inputs are 38 normalized snapshot columns, 24 five-minute bars with 12 channels, the short direction, and the volatility-scaled fixed bracket. The 46 desk-intelligence slots are masked. Publication-age flags remain part of the snapshot and ordered bars. The minimum of the model's base and stress after-cost forecasts must exceed zero. Every passing short gets utility 1 before the allocator multiplies by feasible size. Feasible dollar priority governs order and equal priorities break by symbol. The allocator re-ranks as capacity changes.

The fixed short TP is 5% below fill and SL 3.5% above. The $1,245 mandate limits gross exposure to 1×, open risk to $50, individual planned risk to $6.225, and positions to ten. It caps orders at $250 and 1% of completed five-minute turnover, with a $10 minimum and a 30-bp adverse entry deviation cap. The $24.90 daily limit gates admission. Fees are 4.5 bps per side with 1 bp base or 3 bps stress slippage. Entries use the next minute open in base and one minute later in stress. Barrier hits use trade-candle extremes, with stop priority when both touch in a minute and adverse opening gaps on stops. The carry proxy uses settled rates and traded opens. [Archived fit](../results/ordered-fit.json) · [Archived matched controls](../frozen-diagnostics/backtest.json) · [Frozen protocol](protocol.md) · [Source and data hashes](inputs.json)

**Next development action.** Freeze a single prospective shadow comparison of this checkpoint, the constant control and randomized admission calibrated before launch to match marked capital-time. Collect receipt-timed decision inputs, mark triggers and oracle settlements for the entire window. This directly tests whether the historical advantage persists at comparable exposure with supported execution.

## Reproduce in WSL

From the repository root with the existing research runtime and pinned input cache, run the following. The trade audit reuses its saved local capture extract. The optional mark capture check requires the local SQLite archive.

```sh
r=reports/portfolio-entry/autonomous-entry/payoff-exits/short-admission
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2
data/research/python "$r/run.py" manifest
data/research/python "$r/run.py" teacher
data/research/python "$r/run.py" development
data/research/python "$r/run.py" final
data/research/python "$r/verify_admissions.py"
data/research/python "$r/audit.py"
data/research/python "$r/check_mark_capture.py" --immutable
```

Each forecast ledger contains decision milliseconds, the repository's asset index, both short forecasts, and the gate decision. Each trade ledger records the chosen arm, mode, exact decision and fill, size, bracket, exit, fees, carry and after-cost outcome.

- March–May [forecasts](teacher-short-forecasts.npz) and [trade ledger](teacher-trades.jsonl.gz)
- May–August [forecasts](development-short-forecasts.npz) and [trade ledger](development-trades.jsonl.gz)
- August–November [forecasts](final-short-forecasts.npz) and [trade ledger](final-trades.jsonl.gz)
- [Admission verification](admission-verification.json) and [local candle extract used in verification](capture-evidence.json.gz)
