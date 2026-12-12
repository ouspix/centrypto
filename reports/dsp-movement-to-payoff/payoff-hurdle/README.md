# Historical payoff thresholds and matched training

**The 5 bp filter improved August–December returns in every active matched fit on the original schedule. July stayed below cash on average. Feeding the movement and side probabilities into the payoff head did not produce a repeatable gain.** The extra pass changed whether the neural models traded at all. The seed then changed trading volume and concentration.

## New matched results

Net USDC on independent 2,500 USDC accounts, after 4.5 bp taker fees per fill, 5 bp adverse slippage per fill and the original funding convention. Entry uses the first qualifying native print from two seconds after the clock. Each neural result averages six separate accounts equally, crossing three seeds with one and two passes. The range is uncertainty about different prices at the same first qualifying millisecond. All admitted outcomes in this primary comparison were resolved.

| Evaluation period (UTC) | J0 >0 bp | J0 >5 bp | J1 >0 bp | J1 >5 bp |
|---|---:|---:|---:|---:|
| June 1–30 | −2.53 to −1.85 | +3.80 | +1.45 to +1.96 | +3.80 |
| July 1–15 | −3.73 to −3.49 | −1.35 to −1.29 | −5.43 to −5.28 | −0.96 to −0.91 |
| July 16–31 | −0.034 to −0.027 | −0.034 to −0.027 | −0.034 to −0.027 | −0.034 to −0.027 |
| August 1–December 1, 07:40 | −7.45 to −5.65 | +14.54 to +15.30 | −9.57 to −7.82 | +13.88 to +14.67 |

The final row at the stricter hurdle returned **+0.582% to +0.612% for J0** and **+0.555% to +0.587% for J1**. The late results at 2.5 bp slippage per fill were +15.49 to +16.25 USDC and +14.79 to +15.57 USDC, respectively. June's positive cutoff result for both models came from the same **one ZEC trade** for seed 29. Each active two-pass account lost in July 1–15 under the stricter cutoff. In July 16–31, seed 29 lost enough to outweigh the one shared winning trade taken by seeds 17 and 43. [Means](evidence/primary-means.csv) · [Every original-schedule account and sensitivity](evidence/sensitivity-means.csv) · [Per-fit attribution](evidence/primary-attribution.csv)

### What drove the results

- **Training duration drove participation.** On the original late schedule all one-pass neural fits stayed flat. All six two-pass J0/J1 fits traded. At >5 bp the two-pass J0 fits took 18, 83 and 12 trades for seeds 17, 29 and 43. J1 took 16, 80 and 12. The late mean across active two-pass fits was +29.09 to +30.60 USDC for J0 and +27.76 to +29.33 USDC for J1. The original seed-17 CPU refits matched every published proposal on asset, side, horizon and timestamp at both hurdles, with maximum score differences of 0.049 bp for J0 and 0.008 bp for J1. [Fit and pass means](evidence/primary-pass-means.csv) · [CPU reference parity](evidence/cpu-reference-parity.csv)
- **The stricter cutoff improved the measured late returns.** Comparing matched tickets with shared prices gives a late gain of +20.74 to +22.21 USDC per J0 account and +22.32 to +23.61 per J1 account. Seven-day intervals with family-wise adjustment span −3.98 to +66.82 and −1.81 to +69.01 USDC. The historical gains beat nearly all 64 same-volume random filters. Twice-fitted seed 29 had the broadest trading activity, and removing its two best dates turned both accounts negative. [Paired contrasts](evidence/primary-contrasts.csv) · [Random thinning](evidence/thinning-summary.csv) · [Best-day influence](evidence/primary-influence.csv)
- **The direct link from movement and side scores added little.** At the 5 bp hurdle, the late paired J1–J0 difference was −0.68 to −0.62 USDC. Its seven-day interval spanned −3.09 to +1.40 USDC. Across all four evaluated periods, the paired differences at either hurdle were close to zero. This also separates the original seed-17 result from a conclusion about the architecture. [Paired contrasts](evidence/primary-contrasts.csv)
- **Learning the representation made the threshold easier to reach, while the economic benefit remained regime-specific.** The no-pretraining payoff-only control had some profitable late trades at >0 from seed 43. It submitted zero at >5 on the original clock. Ridge with the same 5 bp cutoff earned +20.34 to +23.49 USDC late after the archive repair, more than either six-fit mean. Ridge above zero also made +10.68 to +11.57 USDC in July 1–15, when both neural means were negative, and lost during June. The matched 30-minute long reproduced every stricter original-schedule account except the two late seed-29 fits, where the model's shorter holds changed admissions and added roughly six USDC at the conservative fill prices. [Ridge and payoff-only controls](evidence/primary-means.csv) · [Matched long comparison](evidence/long-control.csv)

### Clock, cost and archive checks

At the original late clock, raising entry latency from two to ten seconds retained +14.44 to +14.91 USDC for J0 and +13.81 to +14.29 USDC for J1 at 5 bp slippage. At the ten separate fixed offsets, with the same common 10-minute blocks, the stricter late policy's identified lower net was positive at seven offsets for each model and latency. Four offsets had complete late accounts. Both models made money on three of those four and lost on offset 9 at both delays. The six incomplete offsets each have one or two unresolved orders across the six accounts for each model. Their identified sums can move as unknown executions are resolved and positions become eligible. The per-account table records the observed contribution, reservation sensitivity and the average unknown P&L required to erase that contribution. [Clock and cost sensitivities](evidence/sensitivity-means.csv) · [Per-fit early and late accounts](evidence/original-accounts.csv)

The initial tape pass checked 40,509 requested native endpoint clocks across the three folds. All 170 available daily raw files matched their pinned archive digests. Native hourly candles and flagged fills resolved three June endpoint minutes. Contiguous HyperCore block prefixes resolved twelve originally scheduled endpoint minutes on the new original-schedule replays, with further prefixes used for the fixed offsets and entry-delay checks. All original-clock accounts reconcile at both delays and both slippage assumptions. At the remaining August 22 gaps, hourly reconstruction did not meet the candle validation and the archive timestamp lookup returned no block. In one October 29 sensitivity, the independent hour and native blocks agreed there was no print anywhere in the required exit minute. The fixed exit policy leaves that position's P&L unresolved. [Runtime input and output digests](evidence/manifest.json)

These historical data support a narrower conclusion than the frozen audit alone suggested. A buffer above zero suppressed many poor trades and improved the late replay, including after a ten-second entry delay on the original clock. The size of that gain varied across clock offsets and training seeds. All tested dates were exposed, and the 5 bp threshold originated from inspecting the frozen ledger. Executions use historical prints with modeled slippage. Depth at the hypothetical fills remains unknown.


## What the ZIP audit established

The supplied independent replay reproduced all 48 original account rows at commit `0a0cf665`. Its six result files matched byte for byte. It used the corrected order ledger and its execution bounds, funding factors and scores. The calculation independently checks account arithmetic and trade admission from those inputs. The earlier recovery report supplies the native print evidence. [Reproduction and hashes](evidence/audit-reproduction.json) · [Native trade recovery](../full-pretest/endpoint-recovery/README.md)

| Frozen late fit, seed 17 | Score hurdle | Trades | Net USDC at 2.5 bp slippage per side | Net USDC at 5 bp per side |
|---|---:|---:|---:|---:|
| J0 | >0 bp | 66 | +7.81 to +10.25 | +4.51 to +6.94 |
| J0 | >5 bp | 18 | +40.25 to +41.39 | +39.33 to +40.46 |
| J1 | >0 bp | 64 | +8.86 to +11.15 | +5.66 to +7.95 |
| J1 | >5 bp | 16 | +34.73 to +35.87 | +33.91 to +35.05 |

At 5 bp slippage, the stricter rule skips 52 J0 trades that together lost 27.19–29.21 USDC and admits four previously blocked trades that gained 5.61–6.34 USDC. The corresponding J1 figures are 51 skipped trades losing 22.76–24.36 USDC and three newly admitted trades gaining 3.89–4.34 USDC. With the stricter filter, all 16 J1 trades are in J0's book. Two additional J0 winners explain the entire 5.41 USDC gap. At the original hurdle, removing October 30 alone puts both frozen models below cash. At the stricter hurdle, removing the two best dates, August 22 and October 30, leaves J0 at +14.95 to +16.04 USDC and J1 at +13.82 to +14.91 USDC. None of 64 random thinnings to the same proposal count reached either strict filter's lower net bound. These are exploratory checks for a cutoff chosen on the same ledger. [Attribution](evidence/audit-hurdle-attribution.csv) · [Common executed trades](evidence/audit-paired-differences.csv) · [Concentration and thinning](evidence/audit-stress.csv)

The original validation chose two passes for both seed-17 models and one pass for seeds 29 and 43. Only seed 17 submitted orders. That design confounds seed and training duration. The follow-up fixes both pass counts for each seed and includes a payoff-only encoder with fresh weights. J0 shares the movement loss and initialization with J1. The J0–J1 comparison isolates direct use of the movement and side probabilities. The J0–payoff-only comparison measures their combined initialization and auxiliary supervision effect.

## Historical inputs

The saved data end December 1, 2026 at 07:40 UTC. Forecast runs use the native 14-contract roster and original point-in-time feature archive. The earliest evaluation begins June 1 after the May-selected warning checkpoint is available. The synchronized clock grid tracks every minute and marks which 10-minute blocks support all offsets. Earlier fit rows whose payoff horizon reaches a split are purged. The prior data vintages contain measured receipt gates where they were captured. The later packed inputs inherit the same historical bar-availability assumptions as the original payoff study. All dates in the pinned archive have been exposed. [Protocol](PROTOCOL.md) · [Split and hashes](evidence/split.json) · [Clock coverage](evidence/clock-coverage.csv) · [Original lineage](../DESIGN.md)

The earlier multiscale risk study isolated a +0.068 bp loss reduction from numerical energy and envelope features on native-hour volatility targets. The separate payoff study's timing, size, realized volatility, DSP and peer controls each changed development payoff MSE by less than 0.02 squared bp and submitted no development orders. The movement precursor study also found only a small incremental warning gain after controlling distance. Those results motivate keeping the current native inputs, simple comparisons and two fixed thresholds for this run. [Native risk study](../../dsp-desk-validation/README.md) · [Movement precursors](../../dsp-movement-precursors/README.md) · [Payoff design](../README.md)

## Reproduction

From the repository root in Centrypto Recovery, restore the pinned per-submission panel, teacher and market archive referenced in the [full-pretest manifest](../full-pretest/evidence/submission-manifest.json). Extract the supplied ZIP into `.runtime/dsp-v3/payoff-hurdle-audit/`. The source of all attached outputs and the initial Git revision are pinned in the reproduction receipt. The endpoint stage reads archived prints and the historical recorder using read-only queries.

```bash
study=reports/dsp-movement-to-payoff/payoff-hurdle
py=.runtime/dsp-v3/full-history/cuda-venv/bin/python
"$py" "$study/frozen_audit.py"
"$py" "$study/experiment.py" seal
for fold in original july-dev june; do
  CENTRYPTO_HURDLE_DEVICE=cpu CENTRYPTO_HURDLE_THREADS=4 OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 \
    "$py" -u "$study/experiment.py" train --folds "$fold"
  "$py" -u "$study/proposals.py" "$fold"
  "$py" -u "$study/endpoints.py" "$fold"
  "$py" -u "$study/replay_account.py" "$fold"
  "$py" -u "$study/recover_primary.py" "$fold"
  if [[ "$fold" == original ]]; then
    "$py" -u "$study/recover_blocks.py"
    for round in 1 2 3; do
      "$py" -u "$study/replay_account.py" "$fold"
      "$py" -u "$study/recover_blocks.py" --additional
    done
    "$py" -u "$study/replay_account.py" "$fold"
    "$py" -u "$study/recover_primary.py" "$fold" --sensitivity
    "$py" -u "$study/replay_account.py" "$fold"
    "$py" -u "$study/recover_blocks.py" --sensitivity
  fi
  "$py" -u "$study/replay_account.py" "$fold"
done
"$py" "$study/summarize.py"
"$py" "$study/test_followup.py"
```

The CPU was used for the matched continuation because GPU throughput was limited by concurrent workloads. Training saves each fixed pass with optimizer and sampling state. The earlier published GPU fits and their independently reproduced accounts stay as the comparison record.
