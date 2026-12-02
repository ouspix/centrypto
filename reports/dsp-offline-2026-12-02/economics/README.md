# Historical valuation of the eight incomplete submissions

Seven November submissions now have independently checked entry prices, interim marks and exits. On the v2 candidate’s 1,024 priced trades, net P&L changed from **−$66.78 to −$67.02**. The exposure-matched constant lost **$63.78** on the same $65,850 of resolved entry exposure. The unpriced August TRUMP exit still leaves terminal portfolio equity unknown. The analysis uses the recorded forecasts, admission decisions, sides and sizes from the original historical study. [Before/after results for all arms](before-after.csv) · [Dated portfolio identification](date-identification.csv)

## What prices could be recovered?

| Five-minute origin, UTC | Contract | Entry at +1m | Fixed exit at +5m | Venue trades in the five-minute window |
|---|---|---:|---:|---:|
| Aug 23 08:15 | TRUMP | 2.5339 | Unknown | 212 |
| Nov 20 15:20 | PUMP | 0.002398 | 0.002373 | 867 |
| Nov 23 14:20 | VVV | 26.462 | 26.409 | 516 |
| Nov 23 14:35 | ZEC | 876.23 | 876.19 | 4,418 |
| Nov 23 14:35 | PUMP | 0.002733 | 0.002720 | 947 |
| Nov 23 14:40 | LIT | 2.7055 | 2.7420 | 894 |
| Nov 23 15:05 | LIT | 2.7315 | 2.6919 | 848 |
| Nov 26 20:10 | XMR | 455.84 | 451.81 | 6,844 |

For the seven November cases, 15,334 exchange matches spanned 35 minutes. Each bounded SQD request was bracketed on both sides by native block clocks and all block heights in each retrieved range were present. We retained returned fill order within each block, selected the taker leg and verified one taker per unique trade ID. We checked prices and sizes on both sides of each match. Each reconstructed five-minute set reproduced the exchange's reported open, high, low, close, volume and trade count. Two direct Hyperliquid five-minute snapshots collected on different dates agreed for all seven cases. Actual fills supplied intraminute prices and extremes. The independent native five-minute close also supports each of the seven fixed exit prices. [Contract evidence](cases.csv) · [SQD HyperCore fills API](https://sqd.dev/learn/hyperliquid-perps-data/) · [Hyperliquid candle documentation](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint)

The recorder and VPS returned the same 1,425 native WebSocket observations with identical original receipt and recorded times. Their canonical rows agreed on all 35 sets of prices and volumes across databases. Relative to the reconstructed fills, ten canonical minutes had a different volume, seven of those had a different close, and four had a different high or low. In the first LIT window, two interim marks changed. [All 40 source-minute comparisons, including the August gaps](minute-evidence.csv) · [Trade-level prices and evidence](field-evidence.csv)

For 25 of the 35 November minutes, a stored recorder vintage exactly matched the reconstructed OHLCV. Fourteen had an exact matching receipt at or after the minute closed. Eleven had an exact matching vintage observed only before close. Ten had no exact match. The patch preserves the earliest exact receipt and the earliest post-close exact receipt in separate nullable columns. For the historical outcome-clock experiment, `available_at` is the larger of minute close and earliest matched receipt, falling back to the assumed minute close when the receipt is unknown. The SQD audit retrieval and the native five-minute download have separate timestamps. Matching a pre-close vintage to subsequently reconstructed prices is retrospective evidence. All 35 rows are restricted to pricing historical outcomes. [Sealed 35-minute correction tape](../../../.runtime/dsp-v3/offline-20261202/economics/minute-corrections.parquet)

On August 23, SQD, Hydromancer and Ironflow returned the same 212 TRUMP trade IDs. The five individual minute counts were **125, 66, 21, 0, 0**. The original held quantity was known. The last two minutes had no TRUMP trades in these feeds. The direct exchange endpoint returned no historical one-minute or five-minute rows for this date. Neither database supplied candles in this interval. The local normalized archive supplied the same three observed minutes. The earlier G-drive SQLite backup returned an SQLite corruption error when read in read-only mode. Its contents could not provide independent evidence. The 08:20 exit price and the prior missing mark remain unknown. [Eight-case outcome tape](../../../.runtime/dsp-v3/offline-20261202/economics/outcomes.parquet) · [Local-source checks](../../../.runtime/dsp-v3/offline-20261202/economics/raw/local-search.json) · [Hydromancer archive](https://huggingface.co/datasets/Hydromancer/hyperliquid-reservoir) · [Ironflow trade archive](https://huggingface.co/datasets/ironflow/hyperliquid-trades)

## What changed in the portfolio?

**November 20, 23 and 26** now have known cash flows for all submissions opened on those dates. **Zero additional dates** have fully identified cumulative portfolio values. Twenty-two of the 123 dates in the later period end with an identifiable portfolio. The open August uncertainty carries into the other 101 dates. The v2 candidate has $65,900 of known entries including the $50 TRUMP short. Its $0.035 entry cost is known and its exit cash flow remains unknown. The following drawdowns apply to positions with both endpoints observed. [Candidate daily calendar](candidate-calendar.csv) · [Unresolved quantities and costs by arm](unresolved.csv)

| Later period, dollars | Before net | After net | After cash drawdown | After minute-close MTM drawdown |
|---|---:|---:|---:|---:|
| v1 candidate | −49.41 | −49.59 | 74.69 | 74.70 |
| v1 matched constant | −49.41 | −49.59 | 74.69 | 74.70 |
| v2 candidate | −66.78 | −67.02 | 92.38 | 92.60 |
| v2 matched constant | −63.50 | −63.78 | 96.06 | 96.07 |
| v2 cash | 0.00 | 0.00 | 0.00 | 0.00 |

For v2 the closed-case gross was **+$25.18**, fees **$59.27**, slippage **$32.93** and funding **$0.00**. The frozen admission rule excludes holds that cross a funding settlement. Candidate turnover was $131,718.50 versus $131,725.04 for the matched constant. With the same exposure, existing-forecast sizing lost $67.32 and recent-volatility sizing lost $67.76. The candidate’s daily downside RMS was $2.36 versus $2.45 for the matched constant. The earlier two evaluation periods retained identical valuations. These are native candle and fill-based valuation proxies. Matching a trade print does not establish that the strategy could fill its quantity at that price. [All frozen sizes and comparators](risk-comparison.csv) · [Case-level cash flows](case-arms.csv) · [Minute cash/MTM curves](../../../.runtime/dsp-v3/offline-20261202/economics/event-curves.parquet)

## Reproduction

Use the study Python from the repository root. `capture.py` reads the recorder and VPS in repeatable-read, read-only transactions and requests historical candle and fill data. `native_fills.py` stores the block ranges and deterministic input digests. The pricing steps take the preserved captures offline. Repeating adjudication verifies the sealed Parquet files before using them again.

```bash
P=.runtime/dsp-v3/full-history/cuda-venv/bin/python
D=reports/dsp-offline-2026-12-02/economics
"$P" -B "$D/capture.py"
"$P" -B "$D/local_audit.py"
"$P" -B "$D/native_fills.py"
"$P" -B "$D/adjudicate.py"
"$P" -B "$D/reprice.py"
"$P" -B "$D/test_offline_economics.py" -v
```

The original aggregate audit and frozen input digests precede this work. The eight case prices, 35 minute corrections, full curves and captured inputs have their own digests. [Economic evidence manifest](manifest.json)
