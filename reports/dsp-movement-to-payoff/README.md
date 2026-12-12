# From movement warnings to trading returns

**Latest study.** The [payoff threshold audit and matched refits](payoff-hurdle/README.md) found that a 5 bp filter improved August–December returns on the original schedule. Both neural models averaged below cash in July. Direct movement and direction inputs showed no repeatable payoff gain.

**Later runs.** The [full-history training and review](full-pretest/README.md) expanded the payoff models' training data. The [late trade recovery](full-pretest/endpoint-recovery/README.md) established positive net return in both periods for the two seed-17 per-submission fits. The other seeds stayed in cash.

**The direct connection from movement predictions to the payoff head did not improve trading returns.** Both joint networks held cash on all three seeds. Wider stops changed exits without establishing a matched return improvement. The strongest active alternative's late identified net fell from **+62.18 USDC in archive order to +0.79 USDC with unambiguous exact prints and a short unresolved-reservation window**. The stricter result does not establish an account profit.

The study starts from [6b7b815](https://github.com/ouspix/centrypto/commit/6b7b815390d41674aa00f03a4c662b0390eaba66) and uses historical Hyperliquid data through December 1, 2026 at 07:40 UTC. The volatility replay preserves June–July and August–December exactly. The new economic models use June for fitting and July 1–15 for development. Their common evaluation starts July 16, after the May teacher calibration and the new development period. All these dates are exposed. [Protocol](PROTOCOL.md) · [Amendments](AMENDMENTS.md) · [Evidence and design](DESIGN.md) · [Recovered artifacts](evidence/inventory.csv)

The original signed warning ledger independently reproduces **−6,602.35 USDC** on 4,742 identified tickets from 5,098 scheduled original warnings and **−1,880.92 USDC** on 1,386 of 1,472 alternate warnings. Both older tests used independently funded 1,000 USDC tickets. The new economic panel's 100 USDC tickets and constrained 2,500 USDC account are a separate comparison. Earlier integrated, dense action-value and per-coin policies are retained as recovered evidence. [Original and alternate replay check](evidence/original-signed-bridge.csv) · [Original integrated results](../dsp-joint-net-return/RESULTS.md)

## Wider stops on identical alerts

The earlier result changed both the alerts and the stops. This comparison fixes the **same 2,041 warnings**, then changes only the volatility measure used for the 100 USDC long and short brackets. At the 20% cutoff, the primary strict replay found the following.

| Slippage per fill | Period | Alerts | Priced under both | Old net on its priced pairs | New net on its priced pairs | Net gain on the same priced pairs | Seven-day interval for paired gain |
|---|---|---:|---:|---:|---:|---:|---:|
| 2.5 bp | June–July | 490 | 240 | −86.65 | −82.50 | +2.01 | −0.87 to +5.01 |
| 2.5 bp | August–Dec 1 | 1,551 | 750 | −258.14 | −238.71 | −1.37 | −7.31 to +4.10 |
| 5 bp | June–July | 490 | 256 | −127.13 | −113.07 | +2.59 | −1.14 to +6.75 |
| 5 bp | August–Dec 1 | 1,551 | 821 | −377.97 | −341.17 | −2.15 | −6.99 to +2.84 |

All amounts are USDC. The separate priced totals use different sets of alerts. At base cost, 249 early warnings and 799 late warnings had an unknown execution in at least one arm. A missing contribution averaging just 0.017 USDC early or 0.024 USDC late against the new widths would erase the apparent improvement in the separate subtotals. Matching the tickets also changes the conclusion. At base costs, the archive-order sensitivity reversed the strict comparison's signs, with −2.30 USDC early and +6.30 late on common priced tickets. Neither execution assumption shows repeatable gains. [Scorecard including 30% sensitivity](evidence/paired-widths.csv) · [Full status cross-tab](evidence/paired-status.csv)

The wider stops materially changed trading behavior. At 2.5 bp the count of earlier alerts whose two stops could already trigger on an unchanged print fell from 922 to 170. Verified double stops fell from 978 to 281 across the two periods. Verified timeouts rose from 145 to 874. The matched P&L differences came primarily from gross price moves, while almost identical per-fill costs still dominated the totals. Neither pair rule beat cash on the observed portion. The revised 20% and 30% filter results reproduce the earlier zero-trade decision. [Revised-confidence cash replay](../dsp-three-percent/full-history/scaled/range-study/evidence/trading.csv)

## There was little left after the displacement

The first unique stop was observable before the follower could act. The two sides of the comparison receive the same delayed entry and terminal exit, with the original deadline preserved. Positive gross averages favor the follow direction. The signal was much smaller than the fee and slippage.

| Period | Original warnings | Follow and fade both priced | Median signed move to trigger | Median signed move during latency | Median signed move after entry | Follow gross | Follow net | Fade net | Follower with original brackets |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| June–July | 490 | 222 | 9.31 bp | 0.00 bp | 0.08 bp | +1.32 | −29.76 | −32.40 | −28.22 on 213 |
| August–Dec 1 | 1,551 | 593 | 7.40 bp | 0.00 bp | 0.18 bp | +8.43 | −74.58 | −91.46 | −75.00 on 581 |

The follower saved one leg's round-trip costs relative to the pair and had a small gross advantage over fading. It still averaged only **0.60 and 1.42 bp gross** after feasible entry, against roughly **14 bp** in base costs. The median most favorable observed excursion was 4.52 and 3.81 bp in verified complete post-entry paths. All three actively traded rules lost on priced trades under both the 100 and 200 USDC account scenarios. If an unclear execution keeps collateral reserved until the end of the period, a large share of later tickets are blocked. The short-reservation sensitivity and the individual tickets show the same cost problem. [Displacement ledger summary](evidence/continuation.csv) · [Unresolved and no-trigger states](evidence/continuation-status.csv) · [Account and size sensitivities](evidence/continuation-accounts.csv)

For learned follow/fade/pass, the earlier May cohort used completed-bar evidence and a later qualifying print. It is a different trigger contract from the exact-stop replay. A regularized model fitted 20,766 priced May displacements and chose cash throughout both later test windows. Unconditional follow averaged −13.78 and −13.82 bp on 9,978 and 77,413 priced later fills. The higher-frequency May training cohort supports the finding that waiting left too little expected movement to pay costs under the tested trigger and horizon. [Earlier fit](evidence/bar-continuation.json) · [Later outcomes](evidence/bar-continuation.csv)

## Feeding movement predictions into the economic head

The two principal models shared the same encoder, prior weights, costed payoff targets, auxiliary labels, parameters, training opportunities and epoch selection. The latent-only version, J0, passes zeroes in the movement and side probability slots. The connected version, J1, passes its estimated probabilities through those slots. The detached J1 sensitivity sees the same probabilities while blocking the payoff gradient through that specific connection. Verification confirmed the connection is active in J1 and blocked in J0. [Training ledger](evidence/training.json) · [Code](payoff_net.py) · [Verification](evidence/verification.json)

C2 used the same starting encoder and only the payoff loss on this panel. C2 versus J0 therefore isolates auxiliary supervision during this fit. The earlier integrated study's fresh-encoder economic control also stayed in cash on its original and alternate schedules. [Earlier forced and cash-enabled comparisons](../dsp-joint-net-return/RESULTS.md)

The June fitting panel contained **197,266** priced coin/horizon combinations, or **394,532** payoff observations across the two signs. July development had 184,058 priced action labels. The two test windows had 189,120 and 1,478,352. These are counts of overlapping actions, with dependence across horizons, signs and coins. The test uses both long and short labels when they are identified and keeps missing outcomes out of the loss. [Coverage by coin and horizon](evidence/panel-coverage.csv)

| Policy | July 16–31 net | August–Dec 1 net | Execution interpretation |
|---|---:|---:|---|
| Cash | 0.00 | 0.00 | Exact |
| J0, every seed | 0.00 | 0.00 | Exact, zero orders |
| J1, every seed | 0.00 | 0.00 | Exact, zero orders |
| Return-only neural and each frozen-transfer arm | 0.00 | 0.00 | Exact, zero orders |
| Small tree | −13.06 | −79.89 | Identified contribution on 140 and 624 priced trades |
| Regularized linear | +0.27 | +62.18 | Archive-order contribution on 3 and 102 priced trades, with four unresolved late |
| Signed gross-return linear | +0.27 | +62.91 | Archive-order contribution on 3 and 101 priced trades, with four unresolved late |

Returns use USDC and 2,500 USDC initial capital per period. The linear result uses a simulated first print in archive order, and its small early gain flips to −0.03 USDC with a slower entry. At 5 bp per fill its identified contribution remains +0.12 USDC early and +57.05 late. Much of the late gain is concentrated in LIT and TRUMP. [Cash, costs, delays and fixed horizons](evidence/economic-scorecard.csv) · [Concentration](evidence/economic-by-coin-horizon.csv)

The exploratory exact-print audit followed the frozen linear orders across 49 archive dates. Of the 137 late orders, 50 had strictly identifiable candidate endpoints and financing before account constraints. Conflicting first prices at the same millisecond affected 53 entries and 22 exits. Eleven entries and one exit remained otherwise unknown. With reserves released at the end of the planned execution window in the unresolved scenario, the account priced **41**, left **72** admitted orders unresolved and blocked **24**. At 2.5 bp slippage it identified **+0.79 USDC**. At 5 bp the same priced support lost **1.26 USDC**. Its early identified result was **+0.15 USDC** on two priced trades, with one unresolved and one blocked. A ten-second entry delay changed the identified early result to **−0.69 USDC**. Holding unresolved reserves through the late period end instead left six priced trades and gave +18.98 USDC on that smaller, heavily filtered path. These are execution and capital sensitivities. [Exact endpoint status](evidence/strict-linear-status.csv) · [Capital and cost scenarios](evidence/strict-linear-accounts.csv) · [Native trade receipts](evidence/strict-linear-provenance.json)

Every seed of J0 and J1 selected its first pass by July payoff MSE. All means remained too low to issue an order. The connection changed payoff MSE by less than 0.001 squared bp in each period and seed. The seed-17 models gave the top available action roughly **−14 bp** on average. When the development score quantile forces some issuance below zero, seed-17 J0 identified −30.20 and −174.56 USDC and J1 identified −29.75 and −176.83 USDC. The connection did not change the practical decision and did not reveal a repeatable payable ranking at a higher issuance rate. [All payoff scores](evidence/payoff-scores.csv) · [Post-selection calibration and slices](evidence/economic-subgroups.csv) · [Synchronized daily policy comparison](evidence/paired-blocks.csv)

A constant **−14 bp** forecast nearly matched the neural scores. Seed-17 J1 improved average squared error by 0.017 squared bp early and worsened it by 0.023 late. The top 1% of absolute errors accounted for 31% and 35% of the constant forecast's squared loss. The observed economic objective is therefore dominated by a small share of large errors, while the fitted means stayed close to the cost hurdle for both sides. [Cost-only comparison and tail attribution](evidence/forecast-vs-cost-only.csv) · [Tail concentration](evidence/payoff-tails.csv)

The timing, size and one-hour risk proxy additions, causal multiscale energy, and explicit peer removal were each screened on the same development sample. None lowered payoff MSE by as much as 0.02 squared bp against a baseline of 2,332.53. They also selected zero development orders. This is a development result for the specified proxies and feature reuse. The test does not identify independent economic information from unmatched teacher archives. [All screen outcomes](evidence/payoff-scores.csv) · [Auxiliary movement and side diagnostics](evidence/auxiliary-calibration.csv)

The strongest supported result is negative for this neural objective and decision rule. An earlier signed warning or volatility result can still measure movement correctly while offering insufficient expected directional return. Linear profitability remains unresolved under exact fill requirements. An average loss of about one cent across the 72 unresolved admitted late trades would erase the +0.79 USDC identified subtotal in the short-reservation scenario, even before accounting for any change in later admissions.

## Export

The development rule selected J0 with seed 29. The fitted checkpoint and standalone TorchScript include the encoder, model heads, normalization, causal width and reference calculation inputs, roster and fixed decision rule. Once the causal input tensors are built, standalone inference requires no other forecasting checkpoint. Use the [model card](MODEL_CARD.md) for tensor order and units. Cross-clock perturbation and export parity passed. The exported policy provides an abstention trace. No winning or losing issued neural trace exists because it never entered a position. [TorchScript export](evidence/portable-inference.pt) · [Fitted state](evidence/movement-to-payoff.pt) · [Decision trace](evidence/decision-traces.csv)

## Verdicts

| Question | Verdict | What the comparison can establish | Smallest useful check where evidence remains incomplete |
|---|---|---|---|
| Did revised widths improve the same trades? | Inconclusive | Base-cost strict net moved +2.01 and −1.37 USDC on 240 and 750 common priced pairs. Seven-day intervals straddle zero, and archive ordering reverses the signs. | Recover the highest-impact missing executions among the 249 and 799 warnings with an unknown arm. |
| How much movement remained after the trigger? | Supported | Follow gross averaged +0.60 and +1.42 bp on 222 and 593 common priced fills. About 14 bp of costs exceeded the observed continuation. | Improve fill ordering for the unresolved entries and common terminal exits. |
| Did a delayed single position help? | Negative for profit | Follow lost 29.76 and 74.58 USDC at 100 USDC per position on the priced portion. One leg avoided costs, and modest continuation made follow better than fade, while neither beat zero. | Restrict a fresh test to a preregistered price displacement with independent evidence of a larger residual move. |
| Did transferred movement information improve return-only neural? | Negative for this policy | C2, frozen scores, frozen latent state and both together returned exactly zero in both windows. The conclusion applies to the tested horizon and economic head. | Compare their payoff forecasts on a new dated sample with enough profitable counterfactual tickets to isolate ranking. |
| Did explicit probabilities improve joint training? | Negative | J1 and J0 tied cash and each other for all three seeds. In the fixed development-quantile sensitivity both lost after costs, with no stable advantage. | Preserve the architectural isolation in independent dates if a different economic target supplies a payable edge. |
| Did timing, size, RV, multiscale energy or peers contribute independently? | Inconclusive outside development | Every isolated proxy screen changed July MSE by less than 0.02 squared bp on 184,058 priced action labels and placed zero development orders. Untested external teacher versions retain their earlier findings. | Match the dated archived teacher outputs to candidate-wide clocks before testing their distinct features. |
| Did broader coin/horizon selection beat cash and fixed horizons? | Negative for the neural policies | The neural selector and the fixed-horizon versions all earned zero. Strict verification reduced the most active profitable linear subtotal to +0.79 USDC late, with 72 unresolved admitted trades and a loss at 5 bp. | Recover source ordering for the ambiguous linear fills and test the frozen policy on independent dates. |
| Do conclusions survive practical sensitivities? | Supported for neural abstention, inconclusive for broader profitability | Changing costs or entry latency on zero orders leaves exact zero. Active alternatives depend on period, execution evidence, and unknown reservations. These are exposed dates. | Recover strict candidate-wide action labels on earlier and later dates before drawing broader profitability conclusions. |

## Replay and recovery

```bash
bash reports/dsp-movement-to-payoff/run.sh lineage paired panel continuation continuation_accounts payoff_eval analysis forecast_diagnostics strict_endpoints verify
.runtime/dsp-v3/full-history/cuda-venv/bin/python \
  reports/dsp-movement-to-payoff/strict_endpoints.py --benchmarks
```

Run from the Centrypto Recovery checkout. The default interpreter is `.runtime/dsp-v3/full-history/cuda-venv/bin/python`. The inputs are the native minute tapes, original warning and trade ledgers, dated market marks, and frozen encoder in the paths and hashes recorded by [inventory](evidence/inventory.csv), [paired input and ledger receipts](evidence/paired-manifest.json) and [panel manifest](evidence/panel-manifest.json). Recover exact original files from the same checkout or the [native archive procedure](../dsp-warning-breakout/RECOVERY.md). This study directory holds the compact results and model export. Large derived arrays, scores, trade ledgers and sampled window extracts live under `.runtime/dsp-v3/movement-to-payoff/`. Untracked parent inputs present in the recovery filesystem are listed explicitly in the inventory.

The RTX 4080 fitted 19 registered neural configurations in 42.16 seconds of recorded fitting and development inference. The high-water mark was 340 MB of PyTorch CUDA allocation for a training configuration after its counter reset. Archive reading, panel construction, Python startup and whole-program inference are outside those counters. [Hardware and runtime](evidence/environment.json)
