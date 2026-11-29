# Local PostgreSQL for the ordered-short shadow study

The `Centrypto-Postgres` WSL2 distro runs a Docker PostgreSQL 17 container. Its persistent named volume is inside the distro's ext4 disk at `F:\WSL\Centrypto-Postgres\ext4.vhdx`. The server uses loopback port 5544. The research collectors use a restricted login and a private password file in the recovery workspace's data directory. The Windows task `Centrypto-Postgres-WSL` keeps the distro running for the signed-in user. Docker restarts the container when the distro starts.

The shadow mark, candle and news collectors write to PostgreSQL. A single exporter publishes the same compressed bytes, deduplication keys, and original request and receipt timestamps into the original SQLite compatibility database. The exporter marks a record as published only after SQLite commits it. Retrying the export preserves one copy per observation. The existing public-market recorder continues to collect funding and other feeds for its own consumers. The exporter mirrors its settled funding-rate rows into PostgreSQL for this study.

The original SQLite database also holds the pre-migration observations. The existing frozen evaluator reads that compatibility archive and the shared funding database through its original code. The operational storage change leaves the experiment lock intact.

The live cutover was November 29, 2026 at 13:10 CET during warm-up. The importer and verifier matched all 833,153 pre-cutover observations, including the original receipts and compressed payloads. The PostgreSQL container runs 17.12 and its named volume mounts inside the F: distro. PostgreSQL also records the settled funding-rate mirror. [Migration verification](migration-verification.json)

## Operations

From Windows, verify the separate instance and its persistent mount.

```powershell
wsl -d Centrypto-Postgres -u root --cd /root -- docker compose -f /root/centrypto-shadow-compose.yaml ps
wsl -d Centrypto-Postgres -u root --cd /root -- docker volume inspect centrypto-ordered-shadow-pgdata
Get-ScheduledTask -TaskName Centrypto-Postgres-WSL
```

From the recovery WSL workspace, check the collectors and test the database connection.

```sh
systemctl --user status centrypto-ordered-short-marks.service centrypto-ordered-short-capture.service centrypto-ordered-short-sqlite-export.service
pg_isready -h 127.0.0.1 -p 5544 -d ordered_shadow
```

The original candle capture and valuation units remain in the parent directory. The new service drop-ins select the PostgreSQL runtime. Database initialization files and the local Windows task contain no repository-tracked passwords. The recorder account has no superuser or database-creation privileges.

[Container configuration](compose.yaml) · [Schema](schema.sql) · [Runtime and migration](archive_runtime.py) · [Export service](centrypto-ordered-short-sqlite-export.service) · [Frozen study lock](../lock.json)
