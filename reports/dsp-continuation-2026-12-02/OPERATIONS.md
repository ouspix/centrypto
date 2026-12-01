# Running and recovering the isolated research observer

The checkout is `/srv/centrypto-checkpoint` in the Centrypto-Recovery WSL distribution. The existing public-feed capture supplies timestamped files and the existing model forecasts. The new services open the older SQLite ledger read-only. Their only databases are under `.runtime/dsp-v3/continuation-20261202/`. They have no order-submission code or API-wallet dependency.

## Verify and start

Run as the `centrypto` Linux user from the checkout root. The CUDA research Python and the December 1 frozen archive are prerequisites. The audit index identifies the large files by digest. The adjacent upstream-sources.tar.gz contains the small dependency sources and configurations at their original checkout-relative paths. Verify its digest against evidence/dependency-bundle.json before restoring it into an empty checkout. Existing registered checkpoints and calibrators must be recovered from those files when moving the recorder. Rebuilding new weights into a registered directory would change the experiment.

```bash
D=reports/dsp-continuation-2026-12-02
R=.runtime/dsp-v3/continuation-20261202
P=.runtime/dsp-v3/full-history/cuda-venv/bin/python
export PYTHONPATH=.runtime/dsp-v3/forward-60d/software/src:.runtime/dsp-v3/forward-60d/software/examples
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2
"$P" "$D/src/ops.py" verify
install -m 0644 "$D"/units/* "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now centrypto-dsp-continuation.service centrypto-dsp-risk-v2.service centrypto-dsp-continuation-report.timer
"$P" "$D/src/ops.py" probe
"$P" "$D/src/ops.py" status
```

The verify command checks commitment content against the shared ledger, the freeze ordering and hashes of the complete inference bundle. It also checks the separately versioned risk-use calibration. Linux user services survive closing this chat and have failure restart enabled. The WSL host, parent data collector, GPU and network must be available. Inspect units with `systemctl --user status` and logs with `journalctl --user -u centrypto-dsp-continuation.service`.

## Capture, restart and endpoint

Every scheduled boundary is inserted before evaluation. The primary recorder issues only on the current boundary after the original bundle exists, within 55 seconds. Its completion and post-commit availability are separate records. A crash between those writes leaves an unacknowledged, unscorable batch. The risk-use sidecar has a 58-second deadline and reads only acknowledged eligible forecasts. Both deadlines precede the assumed minute-one entry. Expired boundaries become immutable misses. Repeated starts reuse the same schedule and primary keys.

To recover a service, restart its own unit and run `ops.py probe`. Preserve the existing SQLite files including WAL files. A live database backup should use SQLite's backup API. The collector retries missing outcomes for 72 hours, stores partial size endpoints separately, and retains measured label receipt, underlying minutes and the matching five-minute bar. The daily report runs at 00:07:45 UTC. It writes the two runtime status files and a one-time `FINAL.json` after the fixed window and settlement grace. The study ends January 29 at 00:00 UTC. Final adjudication is due February 1, 2027, after 00:05 UTC. The pre-existing forward service has its own endpoint.

## Reproduce the historical addendum

The repository includes compact CSV and JSON evidence. From the environment above, this command repeats the historical fits and replays into a *new* directory and checks six tables against the reported outputs. It reads the shared historical sources without opening the live ledgers for writing. The scratch directory must not already exist.

```bash
"$P" "$D/src/replay_check.py" "$R/my-independent-replay"
"$P" "$D/src/test_continuation.py"
```

The primary execution database exposes a normalized `trade_ledger` view with 45,739,260 scenario/decision rows. Its scheduled tape and policy definitions preserve exclusions, including submissions without a known exit. Query it read-only with DuckDB. For example, the following projection gives the positive-notional trades in the disputed scenario.

```sql
SELECT origin, coin, side, signal_available_ms, entry_time, exit_time,
       entry_price, exit_price, quantity, entry_notional,
       gross_pnl, fees, funding, slippage, net_pnl, reason
FROM trade_ledger
WHERE stage = 'reserve' AND scenario = 'historical-combined'
  AND model = 'current-static' AND lag = 2 AND nominal = 100
  AND reason = 'scored'
ORDER BY origin, coin;
```

For missing decisions or skipped opportunities, drop the final reason filter and group by reason. The historical-combined population uses the old future-completeness and execution-minute volume screens only to reproduce the publication. The fixed-submissions population applies the same past-volume screen and identical signal threshold to every latency/cost arm. Run `historical_checks.py` to rescore the candle-repair variants and selected blend diagnostics, and `audit.py` to independently reconcile cashflows and check common submission identifiers. The one-hour pilot's complete events, probabilities, weights and day-level scores are indexed separately.

