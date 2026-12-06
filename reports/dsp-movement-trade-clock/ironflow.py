"""Fetch the pinned secondary native trade tape for the early later period."""
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from urllib.request import urlopen

import duckdb
import numpy as np
import pandas as pd

from trade_input import OUT, RATE_LIMIT, archive_delivery, sha

REPO = "ironflow/hyperliquid-trades"
REV = "87c35d7c9794e8aa127e3fbc7def1eff5e0b80dd"
BASE = "https://huggingface.co"
DEST = OUT / "ironflow"


def fetch(job):
    day, windows, entry = job
    source = f"{BASE}/datasets/{REPO}/resolve/{REV}/{entry['path']}"
    receipt = DEST / f"{day}.json"
    out = DEST / f"{day}.parquet"
    if receipt.is_file():
        old = json.loads(receipt.read_text())
        if old.get("status") == "fetched":
            assert sha(out) == old["selected_sha256"]
            return old
    if RATE_LIMIT.is_set():
        return dict(day=day, status="rate_limited", rows=0)
    ts = np.sort(windows.origin.unique())
    conditions = " OR ".join("(timestamp>=? AND timestamp<?)" for _ in ts)
    limits = pd.to_datetime(np.ravel(np.column_stack((ts, ts + 300000))),
                            unit="ms", utc=True).to_pydatetime().tolist()
    rec = dict(day=day, source=source, source_lfs_sha256=entry["lfs"]["oid"])
    delivery = source
    try:
        delivery = archive_delivery(source)
        with duckdb.connect(config={"threads": 1, "memory_limit": "512MB", "TimeZone": "UTC",
                                     "http_timeout": "15", "http_retries": "1",
                                     "allow_asterisks_in_http_paths": "true"}) as db:
            db.execute("LOAD httpfs")
            db.register("wanted", windows[["origin", "symbol"]])
            sql = f"""
                WITH t AS (
                    SELECT coin, 'hyperliquid' AS dex, market_class AS asset_class,
                           'USDC' AS quote_symbol, price, size, tid AS trade_id,
                           epoch_ms(timestamp) AS event_ms, file_row_number AS seq
                      FROM read_parquet(?, file_row_number=true)
                     WHERE dex='' AND market_class='perp' AND ({conditions})
                )
                SELECT w.origin, t.* FROM t
                JOIN wanted w ON w.symbol=t.coin
                              AND t.event_ms>=w.origin AND t.event_ms<w.origin+300000
                ORDER BY w.origin,t.coin,t.event_ms,t.seq
            """
            ticks = db.execute(sql, [delivery, *limits]).fetchdf()
        ticks.to_parquet(out.with_suffix(".partial"), index=False, compression="zstd")
        out.with_suffix(".partial").replace(out)
        rec.update(status="fetched", selected_sha256=sha(out), rows=len(ticks))
    except (OSError, duckdb.Error, subprocess.SubprocessError) as error:
        detail = str(error).replace(delivery, source)[:350]
        if "429" in detail:
            RATE_LIMIT.set()
        rec.update(status="fetch_error", error=detail, rows=0)
    rec["retrieved_utc"] = pd.Timestamp.now(tz="UTC").isoformat()
    receipt.write_text(json.dumps(rec, indent=2) + "\n")
    return rec


def main():
    DEST.mkdir(exist_ok=True, parents=True)
    file = DEST / "catalog.json"
    if not file.exists():
        with urlopen(f"{BASE}/api/datasets/{REPO}/tree/{REV}/data", timeout=20) as res:
            file.write_bytes(res.read())
    catalog = {e["path"][-18:-8]: e for e in json.loads(file.read_text())}
    w = pd.read_csv(OUT / "request-windows.csv")
    use = w[w.date.isin(catalog) & ~w.exact_cross & ~w.conflict]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for r in pool.map(fetch, [(day, g, catalog[day]) for day, g in use.groupby("date")]):
            print(r["day"], r["status"], r["rows"], flush=True)


if __name__ == "__main__":
    main()
