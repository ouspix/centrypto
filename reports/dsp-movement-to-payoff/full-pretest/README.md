# Payoff training on the dense pre-test history

**Late trade recovery.** The later [native replay](endpoint-recovery/README.md) resolved all missing executions for the per-submission fits. Both seed-17 accounts finished above cash in both periods at 2.5 and 5 bp slippage per side. The tables below preserve the pre-recovery comparison.

**Counting verified unfilled submissions as zero reduced the late gains. Neither model established a whole-account profit over cash in both periods.** At seed 17, both models took the same July trade and earned +0.60 USDC at base costs. In the later period J0 earned +8.51 to +9.73 USDC on 38 trades with measurable payoffs and J1 earned +10.97 to +12.15 USDC on 37. Five further admitted trades per model have unknown payoffs. Seeds 29 and 43 earned exactly zero under the primary rule because they stayed in cash. All results are historical simulations on previously examined dates.

## Net USDC after the review corrections

| Training target, seed 17 | Period | Model | Orders | Measurable | Unknown | Blocked | Net at 2.5 bp per side | Net at 5 bp per side |
|---|---|---|---:|---:|---:|---:|---:|---:|
| Filled trades or submitted orders | July 16–31 | Each | 1 | 1 | 0 | 0 | +0.60 | +0.55 |
| Filled trades | Aug 1–Dec 1 | J0 | 64 | 43 | 3 | 18 | +25.87 to +27.42 | +23.70 to +25.25 |
| Filled trades | Aug 1–Dec 1 | J1 | 75 | 50 | 5 | 20 | +26.86 to +28.44 | +24.35 to +25.92 |
| Submitted orders | Aug 1–Dec 1 | J0 | 76 | 38 | 5 | 33 | +8.51 to +9.73 | +6.61 to +7.83 |
| Submitted orders | Aug 1–Dec 1 | J1 | 75 | 37 | 5 | 33 | +10.97 to +12.15 | +9.11 to +10.30 |

The table includes taker fees, adverse slippage and funding valued using the historical rate and a candle price proxy. Cash earned zero. July returned +0.0239% or +0.0219% of 2,500 USDC at the two slippage settings. Late figures sum measurable trades under the period-end reserve assumption. Of the 38 measurable J0 trades after retraining, 16 have an exact price at both ends and 22 have bounded prices. For J1 the split is 15 exact and 22 bounded. At base costs, average losses of 1.70 USDC on the five unresolved J0 trades or 2.19 USDC on the five unresolved J1 trades would erase the lower endpoints, keeping admissions fixed.

Releasing genuinely unresolved reserves at their planned execution-window end admits more orders. At base costs the per-submission late subtotals then become +20.00 to +22.15 USDC for J0 with eight unknown, and +20.30 to +22.39 for J1 with seven unknown. Under archive ordering, the late identified advantage from adding movement and direction probabilities was +2.73 USDC, with a paired seven-day resampling interval of −13.01 to +21.21 USDC. The archive establishes neither a repeatable advantage for J1 nor a full late-period return for either active fit. [All seeds, reserve rules and costs](evidence/submission-comparison.csv) · [Native trade receipts](evidence/submission-strict.json) · [Paired calendar intervals](evidence/submission-intervals.csv)

## Training and test clocks

J0 estimates net payoff from learned price and activity features. J1 also receives the network’s movement and direction probabilities. Both score the same 14 coins, both directions, and 5-, 10-, 15- and 30-minute holds. At most one order is chosen per test clock. The highest score must exceed zero under the primary rule. The account starts each period at 2,500 USDC, allocates 100 USDC per order, and can hold one position per coin. A blocked order has no substitute.

The frozen reference fit used both directions of every priced coin-horizon pair. The per-submission fit adds zero for both directions when a reconciled native minute proves that no qualifying entry print occurred. A missing minute, missing exit or missing required funding input still has unknown payoff. The two targets share all original prices, features, auxiliary labels, seeds (17, 29, 43), architecture, optimizer and loss weights.

| Uses of the November 18, 2025–July 15, 2026 archive | Known filled pairs | Verified cancellations | Total known submission pairs | Minutes with a known action |
|---|---:|---:|---:|---:|
| Initial fit through June 30 | 13,232,004 | 19,866 | 13,251,870 | 323,451 |
| July 1–15 validation | 920,506 | 1,117 | 921,623 | 21,577 |
| Final refit through July 15 | 14,153,037 | 20,983 | 14,174,020 | 345,033 |

Each pair supplies a long and a short label. The refit admits labels that mature across the former June-to-July boundary. Its 28,348,040 known signed labels exclude 353,306 eligible coin-horizon pairs with uncertain payoff. The original filled-trade fit had 345,032 eligible training minutes. All six configurations select the lowest validation payoff MSE over four passes and refit from the original initialization through July 15. [Per-submission coverage](evidence/submission-coverage.csv) · [Priced-trade coverage](evidence/full-coverage.csv) · [Training receipts](evidence/submission-training.json)

Both tests use the original 19,918 sampled clocks, one per ten-minute block, on previously examined dates. Training ends at July 16, 2026 00:00 UTC. The early test runs from that boundary until August 1. The late test ends at December 1, 2026 07:40 UTC. [Partition and forecast receipt](evidence/submission-evaluation.json)

## Execution and funding

Entry uses the first qualifying native print at or after two seconds into the decision minute. Exit uses the first print in the terminal minute. Prints are historical fill proxies. Fees are 4.5 bp on each fill’s actual notional. Slippage is adverse at 2.5 or 5 bp per side. For positions crossing settlement, the rate and timestamp are historical. The price used to value funding is the last positive-volume native candle close in the ten minutes before the hour. Reconciliation against the earlier ticket engine tests the shared calculation. The archive establishes no exchange settlement price through that cross-check.

Each endpoint records its timestamp and the lowest and highest verified prices at its first qualifying millisecond. Net return for a fixed entry notional is linear in exit price and affine in inverse entry price. Evaluating the four entry/exit price combinations gives conservative payoff bounds, including fees, funding and slippage. Both bounds release the coin and capital at the verified exit. A known close also releases the position when funding alone remains unknown. The replay verifies that lower and upper price choices admit identical orders. A missing execution keeps its own status. The primary table reserves genuinely unresolved positions through period end. The companion sensitivity releases their reserve at the end of the planned execution window. Missing payoffs do not enter either subtotal. Full-account return is available only on paths with no unresolved admitted trades.

The earlier negative late subtotal arose from reserving tied-price positions through the end of the period. On the frozen seed-17 orders, the corrected strict replay bounds the late J0 subtotal at +25.87 to +27.42 USDC and J1 at +26.86 to +28.44 USDC at 2.5 bp slippage. The two accounts each admit the same trades at either endpoint price extreme. Three J0 and five J1 executions remain unresolved. The July trade earned +0.60 USDC at two-second entry and lost 0.02 USDC in the archive-order ten-second entry sensitivity. The original frozen score tensors reproduce byte for byte. [Original records and hashes](evidence/review-reference.json) · [Frozen replay](evidence/full-strict-accounts.csv) · [New per-order endpoint evidence](evidence/submission-strict-status.csv)

## June participation comparison

The secondary policy uses the 95th percentile of each model’s best eligible score per July development clock. Each frozen June model uses its original development predictions. All twelve model, seed and period comparisons reproduce the original order identities, statuses, timestamps and net values. The separate positive-score rule gave all six June fits zero orders.

| June fit, seed 17 | July orders | July identified net USDC | August–Dec orders | August–Dec identified net USDC |
|---|---:|---:|---:|---:|
| J0 | 299 | −30.20 | 1,835 | −174.56 |
| J1 | 302 | −29.75 | 1,855 | −176.83 |

Each late row has three unresolved orders. The table uses archive ordering with 2.5 bp slippage per side. The scorecards also include the ten-second entry sensitivity, fixed horizons, development-threshold policies and the older uniform-price screening diagnostic. Seven-day intervals describe calendar variation in identified P&L. Endpoint ranges describe uncertainty about print prices. [June comparisons and thresholds](evidence/full-scorecard.csv) · [Per-submission scorecard](evidence/submission-scorecard.csv) · [Calendar intervals](evidence/submission-intervals.csv)

## Reproduction

Seven regression fixtures passed, including a clean archive recovery and idempotent retry from a local synthetic print file. The market-data checks also reconciled all 164 earlier daily marks, every June participation order, both label masks, frozen reference predictions, costs, and identical admissions at both price bounds. [Regression results](evidence/review-tests.txt)

From the repository root in Centrypto Recovery, restore the [original sealed runtime inputs](../README.md) and the pinned native print archive. The first command can initialize a fresh study directory and reuses checksum-verified cached days. The source revision is `6b40203b4363771c26d4b1ecfda7dca92263e3d4`. Existing earlier data spans 164 daily files, with 3,048,894 entry prints reconciled to independent native OHLCV. Some raw files are on `X:/Centrypto-archives/movement-to-payoff-full-pretest/raw/`. The remaining raw files and combined verified daily marks are under `.runtime/dsp-v3/movement-to-payoff-full-pretest/earlier-archive/`.

```bash
study=reports/dsp-movement-to-payoff/full-pretest
python=.runtime/dsp-v3/full-history/cuda-venv/bin/python
"$python" "$study/retry_archive.py" --fast-raw /mnt/x/Centrypto-archives/movement-to-payoff-full-pretest/raw --workers 6
bash "$study/run.sh"
"$python" "$study/test_review.py"
```

With the two fits already on disk, rerun `bash "$study/run.sh" full score_dense strict_dense verify` followed by `bash "$study/run.sh" submission score_dense strict_dense compare_fits verify`. Large panels, progress checkpoints, forecasts and full order ledgers are in `.runtime/dsp-v3/movement-to-payoff-full-pretest/`. The archived pre-review record is in its `pre-review/` subdirectory. [Original protocol](PROTOCOL.md) · [Review protocol](REVIEW_PROTOCOL.md) · [Full manifest](evidence/full-manifest.json) · [Per-submission manifest](evidence/submission-manifest.json)
