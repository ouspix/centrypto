The Centrypto backtest recorder writes to `G:\Backup\Centrypto-Backtest-History\history.sqlite3`. Open it from WSL at `/mnt/g/Backup/Centrypto-Backtest-History/history.sqlite3`. The database and its SQLite rollback journal both live on G:.

The `centrypto-backtest-history.service` systemd unit starts with the `Centrypto-Recovery` distribution. The Windows task named `Centrypto backtest history` starts the distribution at sign-in and keeps it running during the session. The service retries when G: is unmounted or an upstream database is unreachable. Delays beyond the live cache's retention can leave gaps in already expired context. `context_gap` records intervals when the recorder went more than 25 minutes between successful cache reads.

The archive contains these tables. All integer times are Unix milliseconds in UTC.

| Table | Contents |
|---|---|
| `context` | Market and news snapshots, screen pages, desk records, shift briefs, wakes, book configuration, and evidence artifacts. `source_at` is the source timestamp, `captured_at` is the archive observation time, and `payload_gzip` contains the original row JSON. Mutable rows retain the revisions the recorder observes. |
| `candle_observation` | Mainnet minute candle observations, including source receipt and recording times and the original source. Use these timestamps to reconstruct inputs available as of a decision. |
| `candle` and `best_candle` | Native and recovered minute candles for recent mainnet research, with source, receipt, and archive times. `best_candle` prefers an archived collector row where both origins exist. Use this as a historical price series for outcomes. Apply receipt and recording cutoffs when evaluating information available at decision time. |
| `gap_scan` | Per-symbol scan intervals, missing minutes, recoveries, and remaining gaps. Ranges are pairs of UTC milliseconds with an exclusive end. |
| `recorder_status` and `context_gap` | Source progress and interruptions in context capture. |

The first scan covers up to 80 hours of mainnet minute candles for instruments with recent native coverage. Subsequent scans run approximately hourly, overlap the previous four hours, and extend further after interruptions within that lookback. A public Hyperliquid response can fill a missing candle in the archive. Recovered rows carry the actual retrieval timestamp. Minutes without a valid candle remain gaps. The recorder uses read-only transactions for the desk and market databases. Model scoring and trading actions are outside the recorder.

To inspect the service and database from WSL:

```sh
systemctl status centrypto-backtest-history.service
journalctl -u centrypto-backtest-history.service -n 25
python3 - <<'PY'
import sqlite3

uri = "file:/mnt/g/Backup/Centrypto-Backtest-History/history.sqlite3?mode=ro"
with sqlite3.connect(uri, uri=True, timeout=10) as db:
    for row in db.execute(
        "SELECT stream, datetime(updated_at/1000,'unixepoch'), detail "
        "FROM recorder_status ORDER BY stream"
    ):
        print(*row)
PY
```
