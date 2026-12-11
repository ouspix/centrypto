# Training the action-value network on the full pre-test minute history

The early-stopped network earned **21.03 USDC (+0.84%)** on the original schedule in the native-candle replay. It stayed in cash for all 984 alternate decisions and earned **0.00%**. The positive result rests on three original trades. Two of their entries have insufficient native print evidence to establish the full return under the faster print-based execution rule. This study provides no repeatable advantage over cash across schedules.

| Schedule | Decisions | Trades | Net with 2.5 bp slippage per side | Net with 5 bp per side | Cash |
|---|---:|---:|---:|---:|---:|
| Original | 3,395 | 3 | +21.03 USDC (+0.84%) | +19.52 USDC (+0.78%) | 0.00% |
| Alternate | 984 | 0 | 0.00 USDC (0.00%) | 0.00 USDC (0.00%) | 0.00% |

Each account started with 2,500 USDC. The model chose the coin, side and exit distances or stayed flat. Each ticket used 1,000 USDC. The three original trades were longs in TRUMP (+2.35 USDC), LIT (+4.67) and ZEC (+14.01) at base slippage. Their gross P&L was 25.25 USDC. Fees totaled 2.71 USDC, slippage 1.51 USDC and funding zero. ZEC contributed about two-thirds of the net gain. All three native-candle outcomes were identified. [Per-trade evidence](selected-trades.csv) · [Full and matched returns](returns.csv) · [Cost reconciliation](costs.csv)

The separate delayed-print-entry replay identified the TRUMP trade (+10.42 USDC at base slippage and +9.92 at stressed slippage). Historical fills for the LIT and ZEC entries are unknown under that rule. The alternate full print return is zero. Both schedules revisit previously examined dates, using different decision minutes.

## Where the extra training data came from

The earlier economic study inherited a schedule of up to 28 minutes per UTC day. Its pre-August file contained 1,703 June–July decision minutes. It reserved 447 for calibration and had at least one priceable action at 1,255 of the remaining 1,256. That sampling decision explains the earlier figure.

This study rebuilt every minute of the archived panel before August 1 using the same 14 native Hyperliquid contracts and the same 98 model inputs. The native source starts November 18, 2025 at 00:00 UTC. The registered feature panel starts at 00:05. After the required input history, the first usable decision was November 18 at 00:21 UTC. The last was July 31, 2026 at 23:54 UTC. There were 368,635 candidate decision minutes on the panel. Five at the end could consume a label beyond the cutoff, 248 mature minutes had no eligible coin and 177 had no fully priceable eligible coin. The final fit used all **368,205** remaining minutes, including **4,017,395** priced coin-minute observations. Different signs and bracket choices share the same underlying price path. [Coverage and exclusions](coverage.csv) · [Coverage by instrument](contracts.csv)

Native-minute availability in this pre-test archive follows the historical assumption of availability at minute close. Frozen five-minute bars provide the earlier reference anchor where available. Eligibility uses active instruments, the registered barrier and two timely closes; older missing feature values retain their masks. Partial coin coverage at one minute does not exclude other eligible coins from training. The price and settled-funding calculation agrees with the archived payoffs at all 1,703 earlier sampled clocks. The eligible masks matched exactly and eligible input values agreed within 0.00002.

## How early stopping worked

The selection fit used every usable minute through June 30 (323,619 clocks). July 1–15 supplied out-of-fit calibration offsets. July 16–31 supplied the stopping score. The comparison used 8,590 minutes where every eligible coin could be priced, distributed by minute into 48 fixed accounts to approximate the original alert frequency. That restriction favors more observable market periods. No evaluation clock influenced the stopping point.

Epoch 3 gave the highest average validation account return, just +0.00091% across the 48 accounts with eight trades. Epochs 4 and 5 both scored lower, triggering the registered stopping rule. A fresh final model then made exactly three full passes over all usable November–July minutes, including July, retaining the selected epoch's out-of-fit calibration offset. Full-data weighting, early stopping and a larger batch all changed from the older sampled run, so the improvement over its losses cannot be attributed to data volume alone. [Epoch-by-epoch results](selection-epochs.csv) · [Final refit](full-epochs.csv) · [Frozen protocol](PROTOCOL.md)

## Reproduction

From the recovery repository root, run:

```bash
bash reports/dsp-action-values/all-minutes/run.sh
```

The runner rebuilds dense inputs and targets from the native archive, verifies parity with the older sampled tape, resumes training from complete epochs, seals decisions and replays the two accounts. The runtime directory is `.runtime/dsp-v3/action-values/all-minutes/`. It contains dense arrays, both optimizer checkpoints, per-clock decisions and the valuation ledger. [Source digests](inputs.sha256) · [Decisions and checkpoints](decisions.sha256) · [Valuation digest](valuation.sha256)
