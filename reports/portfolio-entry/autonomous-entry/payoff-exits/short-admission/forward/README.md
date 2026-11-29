# Ordered short gate forward shadow study

The research collectors are running in WSL. The November 27 warm-up repair moved mark polling into its own service with an independent SQLite writer. [Capture incident and repair](capture-repair.md) It captures native Hyperliquid one-minute candle versions and their receipts, sampled mark and oracle values, and receipt-timed GDELT batches. The forward replay uses the separate existing public recorder for hourly settled rates. The original shared candle database returned integrity errors during preflight, so the study records the native candle feed independently. All preflight observations precede the evaluation period and supply warm-up. [Hyperliquid candle stream](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions) · [Mark and oracle data](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals) · [GDELT Article List](https://blog.gdeltproject.org/announcing-the-gdelt-article-list-rss-feed/)

The frozen entries run from December 1, 2026 at 01:00 CET through March 1, 2027 at 01:00 CET, exclusive. The end of valuation is March 2 at 01:05 CET. The enabled local timer runs the valuation at 03:10 CET that day. Capture continues through March 3 at 01:05 CET. Both local data services require the WSL user session to be active. The timer is persistent and can catch up after restart. Feed observations during downtime may be missing. [Protocol](protocol.md) · [Freeze and hashes](lock.json)

The random admission rates are **0.05244% in base** and **0.04782% in stress**. Matching used eight calibration seeds on the prior historical replay, then froze 24 separate seed IDs. Mean calibrated capital-time was 0.53% below the historical gate in base and 1.37% above it in stress. The report will measure the realized match over the forward window. [Calibration](calibration.json)

The objective is incremental after-cost value at similar exposure, using the unchanged checkpoint and fixed 5% target and 3.5% stop for shorts. The study reports both the original traded-candle execution model and a sampled native-mark sensitivity. Ten-second sampling can miss crossings. At settlement, the first observed oracle within 15 seconds supplies the funding price proxy. Coverage and attribution checks record the resulting uncertainties. The combined 95% winners, 250 closes and positive net qualification remains separate.

## Operate from the repository root in WSL

```sh
r=reports/portfolio-entry/autonomous-entry/payoff-exits/short-admission/forward
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
data/research/python "$r/verify_forward.py"
data/research/python "$r/evaluate.py" status
systemctl --user status centrypto-ordered-short-capture.service centrypto-ordered-short-marks.service
systemctl --user list-timers centrypto-ordered-short-valuation.timer
```

The pre-period calibration is reproducible via the saved `calibrate.py` and the prior replay cache. The valuation CLI checks the lock and refuses to run before maturity. It will write the per-arm ledgers, forecasts, source hashes, exposure and P&L summaries to `data/research/centrypto/ordered-short-shadow/valuation`. The capture database is `data/research/centrypto/ordered-short-shadow/capture.sqlite`. [Capture service](centrypto-ordered-short-capture.service) · [Valuation timer](centrypto-ordered-short-valuation.timer) · [Valuation code](evaluate.py)
