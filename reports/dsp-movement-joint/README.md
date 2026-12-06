# Can a deep network call the next coin and its direction?

The network got the coin and direction right **317 times** in 5,098 scheduled historical alerts. The incumbent tree with a trained direction estimate got **310**. The network gained 12 verified calls in June–July and lost 5 in August–December 1. The evidence supports keeping the incumbent for movement warnings. Choosing a side remains a separate, less certain decision.

## Same alerts, different questions

Every model had one choice at each of the same 1,703 early and 3,395 later clocks. A joint hit required the chosen coin to start the first new material move among eligible coins, cross the predicted upper or lower barrier, and give at least a full minute of warning before the five-minute window ended. An earlier crossing by another eligible coin defeated the call, including when that earlier crossing was too soon to warn about. Direction means which barrier the price reached first. This study evaluated previously examined native Hyperliquid history through December 1, 2026 at 07:40 UTC. [Sealed protocol](PROTOCOL.md) · [Supplementary checks](EVALUATION_NOTE.md)

| Model at each alert | June–July joint hits | August–Dec. 1 joint hits | Total joint hits | Correct first coin with sufficient lead | Distinct moves warned about under the older either-direction rule |
|---|---:|---:|---:|---:|---:|
| Incumbent tree picks + training-period majority direction | 92 | 188 | 280 | 566 | 2,050 |
| Incumbent tree picks + trained direction tree | 103 | 207 | 310 | 566 | 2,050 |
| New tree trained to pick the first coin + direction tree | 104 | 194 | 298 | 535 | 1,718 |
| Deep network picks coin and direction | **115** | 202 | **317** | 540 | 1,811 |
| Same incumbent coin picks + network direction | 105 | **211** | 316 | 566 | 2,050 |

All reported joint hits happened on distinct episodes here. The incumbent originally had no side output. Its coin choices and its 709 and 1,341 original movement catches reproduced exactly. The new coin tree and network each chose the coin-side pair with the highest estimated joint score. The frozen comparator always retained the incumbent coin choice. Under the earlier any-crossing rule, the network produced 1,643 verified no-crossing alarms and the incumbent produced 1,831. Repeated, short-lead and unresolved warnings account for other differences. [Scorecard](evidence/scorecard.csv)

## How much did the network learn about direction?

On the **same 562 incumbent picks** where the archive establishes the tree picked the first coin, the warning was early enough and the side was known, the direction tree got **310/562 (55.2%)**, the network got **316/562 (56.2%)**, and always predicting the fitting-period majority side got **280/562 (49.8%)**. Up and down were nearly balanced, with 282 up and 280 down. The network's six additional correct side calls on identical coins split +2 early and +4 later. Its estimated advantage in accuracy was 1.07 percentage points, with a paired seven-day interval from −2.48 to +4.40 points. The direction tree assigned better probabilities on these same examples (Brier 0.240 versus 0.244, lower is better). The network called the side correctly on 317 of its own 535 verified first-coin picks with known direction (59.3%). That last percentage applies only after selecting the correct coin and identifying its side. [Matched direction diagnostics](evidence/fixed-side.csv)

## What the archive establishes

There were 1,322 alert clocks with a verified actionable first coin, including 1,313 with a known side. On 705 clocks the eligible coins had no new episode within the window. On 34 clocks an episode provably occurred too soon to warn. The remaining 3,037 clocks had uncertain order, event existence or lead. Multiple coins can cross within the same minute. When the evidence could not establish which crossed first, the score kept that uncertainty. The network had 317 confirmed joint hits and up to 917 possible hits under conservative clock-wise bounds. The incumbent with the direction tree had 310 to 831. These counts do not estimate the success probability of a fresh alert.

| Comparison, network minus comparator | Verified early / later / pooled | Seven-day interval for pooled gain per 100 alerts | Conservative pooled gain bounds in calls |
|---|---:|---:|---:|
| Incumbent coin picks + direction tree | +12 / −5 / **+7** | −0.40 to +0.67 | −374 to +467 |
| New joint tree | +11 / +8 / **+19** | −0.24 to +0.96 | −342 to +351 |

The intervals resample all model decisions together in seven-UTC-day blocks. The bounds allow unresolved outcomes to vary across clocks and cancel identical predictions. Neither comparison establishes a reliable advantage. The earlier exact-timestamp recovery targeted uncertain alerts from older models. Using that same partially recovered tape for every arm keeps it comparable, but coverage can favor an already studied selection. With the native catalog before those targeted repairs, the network scored 171 versus 165 for the incumbent and 162 for the new joint tree. When every in-scope coin in the 14-contract roster could beat a pick, including coins without timely model inputs, the scores were **269 versus 268 and 252**. [Comparisons and bounds](evidence/paired.csv) · [All sensitivity scores](evidence/scorecard.csv)

## What was trained

One 146,180-parameter residual network saw each eligible coin's distance to the two barriers, recent price and activity summaries, and an ordered sequence of 16 completed one-minute returns and high/low ranges. It combined representations across eligible coins at the same clock. Age and receipt eligibility follow the frozen native pipeline, including its historical availability assumptions. Missing inputs had explicit indicators. The model learned to identify the next actionable coin, detect an upcoming move in each coin and estimate which barrier it would cross first. The two new tree heads used the same per-coin inputs and simple peer means.

Fitting used 2,150,476 contract-minute rows at 191,433 clocks prior to April. The archive supported 56,034 certified race labels, of which 28,520 identified an actionable winner, 2,006,427 eligible individual movement labels, and 251,167 proved move-side examples. Six training epochs used one fixed seed. April alone selected epoch 3. All outer predictions were then frozen. The RTX 4080 completed the six epochs, development scoring and outer inference in under a minute on both runs. Retraining reproduced the candidate predictions, alert ledger and score tables byte-for-byte. Boundary tests cover strict event order, ties, unknown sides, missing competitors, the 60-second threshold, the exclusive horizon and future-price invariance. [Fit receipt](evidence/network-fit.json) · [April selection](evidence/epochs.csv) · [Tests](evidence/verification.txt)

For a desk that watches the next coin to move, the incumbent located more verified first coins, 566 versus 540. A direction estimate added historical information on that subset. This retrospective test does not establish a sufficiently reliable joint improvement to replace the tree or economic value from trading the predicted side. [Recovery and runnable commands](RECOVERY.md)
