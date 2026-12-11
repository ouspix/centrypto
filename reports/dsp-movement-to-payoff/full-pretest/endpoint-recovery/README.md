# Recovery of the five late trades per payoff model

Both frozen seed-17 models beat a zero-return cash account in both exposed historical periods, including at the higher slippage charge. The other two predeclared seeds, 29 and 43, submitted no orders for either model and earned exactly zero. July provides only one trade, identical for both models.

| Model | UTC period, 2026 | Trades | Net USDC at 2.5 bp slippage per side | Return on 2,500 USDC | Net USDC at 5 bp per side | Return on 2,500 USDC |
|---|---|---:|---:|---:|---:|---:|
| J0, price and activity | July 16–31 | 1 | +0.60 | +0.024% | +0.55 | +0.022% |
| J1, adds the movement and direction forecasts | July 16–31 | 1 | +0.60 | +0.024% | +0.55 | +0.022% |
| J0 | August 1–December 1, 07:40 | 66 | +7.81 to +10.25 | +0.313% to +0.410% | +4.51 to +6.94 | +0.180% to +0.278% |
| J1 | August 1–December 1, 07:40 | 64 | +8.86 to +11.15 | +0.355% to +0.446% | +5.66 to +7.95 | +0.226% to +0.318% |

The replay charges 4.5 bp taker fees on each filled notional, adverse slippage on entry and exit, and settlement funding under the original mark convention. All entries use 100 USDC exposure. The ranges retain every allowed price at the first qualifying millisecond. Their endpoints are execution-price bounds. Actual depth at the hypothetical fills was unobserved. [All account results and cost components](evidence/accounts.csv)

## What the missing trades changed

Four of the five originally unresolved late orders were the same for both models. At base costs, the TRUMP, PUMP and NEAR longs lost money and the LIT long gained 1.87 USDC. The fifth order was a different losing WLFI long for each model. The five together lost **8.32–8.60 USDC for J0** and **8.40–8.61 USDC for J1**.

The original ledger reserved capital and blocked another order in the same coin until the earlier position could be proved closed. Verified close times admitted 23 later J0 orders and 22 later J1 orders. These orders earned **7.90–8.84 USDC for J0** and **6.50–7.40 USDC for J1**. The late portfolios still finished above cash after including every admitted order. Ten of 76 J0 submissions and eleven of 75 J1 submissions remained legitimately blocked. The two reservation conventions now yield identical accounts. [Recovered and newly admitted orders](evidence/recovered-orders.csv)

## How we established the prices

Eleven missing endpoint minutes across eight distinct orders were sufficient to replay both portfolios. We preserved the original per-submission predictions, known endpoints and admissions as the comparison record.

- For August through October we verified the pinned raw native archive, joined each traded ID to the opposite side of the same execution, and checked unique IDs, timestamps, prices and sizes. In six endpoint minutes the raw low disagreed with the candle low. Excluding fills flagged as liquidations from the extremes reproduced the candle. All prints remained in the count, volume and candidate execution price set. The venue hour, five-minute and minute checks passed. This refinement followed inspection of the discrepant source records, before calculating the revised account results. [Source checks](evidence/source-checks.csv)
- For November 28 the Hyperliquid recorder reconciled with native minute and full five-minute candles. An open or close at a tied timestamp had to match an actual print at that instant. For December 1 the recorder and a separately collected Tardis tape agreed on all prints at the first eligible millisecond. [Endpoint witnesses](evidence/endpoint-witnesses.csv)
- For November 20 PUMP we read consecutive native blocks starting before each execution deadline and ending after the first eligible timestamp. The entry printed at 15:20:02.190 UTC at 0.002381 and the exit at 15:50:01.888 UTC at 0.002353. No hourly funding settlement fell inside this trade. We also recovered both complete five-minute windows. The 867 entry-window and 197 exit-window trades matched the native candles in price, volume and count and yielded the same first prints. Raw header continuity, print IDs, prices and sizes are checked again during replay. [Collector](first_blocks.py)
- We replayed all original intentions in chronological order, confirmed every previously priced trade retained its original net, reproduced both early results and all flat seeds, checked admissions at both price bounds, and reconciled net to gross less fees and slippage plus funding. [Revised order status](evidence/recovered-status.csv) · [Manifest](evidence/manifest.json)

## Reproduction

From the repository root in Centrypto Recovery, use the fixed input and model manifests in the [full-pretest study](../README.md). Historical source extracts, native block responses and the corrected order ledger are stored under `.runtime/dsp-v3/movement-to-payoff-full-pretest/endpoint-recovery/`. The manifests identify the exact raw source, retrieval and digest. With the verified extracts present, replay and tests both run offline. Five regression tests passed, including reproduction of the original five unresolved trades per model and both original late account bounds before the correction.

```bash
study=reports/dsp-movement-to-payoff/full-pretest/endpoint-recovery
py=.runtime/dsp-v3/full-history/cuda-venv/bin/python
"$py" "$study/collect_native.py" official
"$py" "$study/collect_native.py" recorder
"$py" "$study/daily_sources.py"
"$py" "$study/matched_fills.py"
"$py" "$study/native_context.py"
"$py" "$study/native_blocks.py" --pump
"$py" "$study/first_blocks.py"
"$py" "$study/replay_accounts.py"
"$py" "$study/test_recovery.py"
```

[Recovery protocol](PROTOCOL.md) · [Native archive](https://huggingface.co/datasets/Hydromancer/hyperliquid-reservoir) · [Hyperliquid candle API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) · [SQD native fills](https://portal.sqd.dev/datasets/hyperliquid-fills) · [Tardis Hyperliquid archive](https://docs.tardis.dev/historical-data-details/hyperliquid)
