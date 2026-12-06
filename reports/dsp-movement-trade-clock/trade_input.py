"""Frozen decisions and native trade archive recovery, grouped by UTC date."""
import hashlib
import json
import sys
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen
from threading import Event

import duckdb
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "dsp-movement-scaling"))
from warning_data import OUT as PREVIOUS, KEY, MIN, one
from study_common import reference, SCOPE_CODES

ROOT = HERE.parents[1]
OUT = one.RT / "movement-trade-clock"
CACHE = OUT / "trade-days"
REV = "6b40203b4363771c26d4b1ecfda7dca92263e3d4"
BASE = "https://huggingface.co"
REPO = "Hydromancer/hyperliquid-reservoir"
PATH = "fills_perp/hyperliquid"
PRIMARY = ("patterns", "price_all_large")
RATE_LIMIT = Event()
UNCERTAIN = ["missing_or_conflict", "straddles_lead", "straddles_end", "unresolved_timing"]


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verified(path, study):
    old = json.loads((HERE.parent / study / "ARTIFACTS.json").read_text())["members"]
    expected = old[str(path.relative_to(ROOT))]
    assert path.stat().st_size == expected["bytes"] and sha(path) == expected["sha256"], path
    return path


def decisions():
    return pd.read_parquet(verified(PREVIOUS / "alerts.parquet", "dsp-movement-scaling"))


def plan(alerts, ref):
    ambiguous = (alerts.status.isin(UNCERTAIN) |
                 (alerts.status.eq("duplicate") & (alerts.straddles_lead | alerts.straddles_end)))
    subset = alerts[ambiguous]
    rows = []
    for j in (0, 1):
        col = f"bucket{j}"
        allowed = subset[col].isin([SCOPE_CODES.index(s) for s in ("conflict", "unknown_path", "hit")])
        r = subset.loc[allowed, KEY + ["arm", "stage", "status"]].rename(columns={"origin": "warning"})
        r["origin"] = r.warning // (5 * MIN) * (5 * MIN) + j * 5 * MIN
        r["bucket"] = j
        rows.append(r)
    touches = pd.concat(rows, ignore_index=True)
    k = ref[KEY + ["asset_name", "exact_cross", "conflict", "first_hit_mask", "status"]].rename(
        columns={"status": "ref_status"})
    touches = touches.merge(k, on=KEY, how="left", validate="many_to_one")
    touches["date"] = pd.to_datetime(touches.origin, unit="ms", utc=True).dt.strftime("%Y-%m-%d")
    touches["symbol"] = touches.asset_name.str.split(":").str[-1]
    touches.to_parquet(OUT / "requested-alerts.parquet", index=False, compression="zstd")
    windows = touches.drop_duplicates(KEY).drop(columns=["arm", "warning", "stage", "bucket", "status"])
    windows.to_csv(OUT / "request-windows.csv", index=False)
    return windows


def archive_delivery(url):
    """Reuse the archive's single normal redirect for range reads of one file."""
    fields = subprocess.run(["curl", "-sSI", "--max-time", "12", url],
                            capture_output=True, check=True).stdout.decode(errors="replace").splitlines()
    if any(row.startswith("HTTP/") and " 429" in row for row in fields):
        raise OSError("429: archive resolver limit reached")
    for row in fields:
        if row.lower().startswith("location: https://"):
            return row.partition(":")[2].strip()
    return url


def fetch_day(day, windows, file_info):
    out = CACHE / f"{day}.parquet"
    receipt = CACHE / f"{day}.json"
    windows = windows.sort_values(["origin", "symbol"])
    window_keys = windows[["origin", "symbol"]].values.tolist()
    if receipt.exists():
        rec = json.loads(receipt.read_text())
        if rec["status"] in ("fetched", "date_absent") and rec["windows"] == window_keys:
            if rec["status"] == "fetched":
                assert sha(out) == rec["selected_sha256"]
            return rec
    if not file_info:
        rec = dict(day=day, windows=window_keys, status="date_absent", rows=0)
        receipt.write_text(json.dumps(rec, indent=2) + "\n")
        return rec
    if RATE_LIMIT.is_set():
        return dict(day=day, windows=window_keys, status="rate_limited", rows=0)
    url = f"{BASE}/datasets/{REPO}/resolve/{REV}/{file_info['path']}"
    times = sorted(windows.origin.unique())
    # Bare timestamp comparisons permit row-group pruning and avoid scanning
    # unrelated days. Join the exact requested minute windows after filtering.
    clauses = " OR ".join("(timestamp>=? AND timestamp<?)" for _ in times)
    times = np.ravel(np.column_stack([times, np.asarray(times) + 5 * MIN]))
    timestamps = pd.to_datetime(times, unit="ms", utc=True).to_pydatetime().tolist()
    last_error = ""
    for attempt in range(3):
        try:
            delivery = archive_delivery(url)
            with duckdb.connect(config={"threads": 1, "memory_limit": "512MB",
                                        "TimeZone": "UTC", "http_timeout": "16",
                                        "http_retries": "1", "allow_asterisks_in_http_paths": "true"}) as db:
                db.execute("LOAD httpfs")
                db.register("wanted", windows[["origin", "symbol"]])
                sql = f"""
                    WITH t AS (
                        SELECT coin, dex, asset_class, quote_symbol, price, size,
                               trade_id, epoch_ms(timestamp) AS event_ms, file_row_number AS seq
                          FROM read_parquet(?, file_row_number=true)
                         WHERE crossed AND ({clauses})
                    )
                    SELECT w.origin, t.* FROM t
                    JOIN wanted w ON w.symbol=t.coin
                          AND t.event_ms>=w.origin AND t.event_ms<w.origin+300000
                    ORDER BY w.origin,t.coin,t.event_ms,t.seq
                """
                df = db.execute(sql, [delivery, *timestamps]).fetchdf()
            df.to_parquet(out.with_suffix(".partial"), index=False, compression="zstd")
            out.with_suffix(".partial").replace(out)
            rec = dict(day=day, windows=window_keys, status="fetched", rows=len(df),
                       fetched_utc=pd.Timestamp.now(tz="UTC").isoformat(),
                       source=url, lfs_sha256=file_info["lfs"]["oid"],
                       selected_sha256=sha(out), bytes=out.stat().st_size)
            receipt.write_text(json.dumps(rec, indent=2) + "\n")
            return rec
        except (OSError, duckdb.Error, subprocess.SubprocessError) as e:
            last_error = str(e).replace(delivery, url)[:500] if "delivery" in locals() else str(e)[:500]
            if "429" in last_error:
                RATE_LIMIT.set()
                break
            time.sleep(2**attempt)
    rec = dict(day=day, windows=window_keys, status="fetch_error", source=url, error=last_error, rows=0)
    receipt.write_text(json.dumps(rec, indent=2) + "\n")
    return rec


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    CACHE.mkdir(exist_ok=True)
    verified(one.PRIOR / "event-opportunities.parquet", "dsp-movement-detection")
    windows = plan(decisions(), reference().query("stage!='tune'"))
    tasks = windows[~windows.exact_cross & ~windows.conflict].groupby("date", sort=True)
    file = OUT / "source-catalog.json"
    if not file.exists():
        with urlopen(f"{BASE}/api/datasets/{REPO}/tree/{REV}/{PATH}?limit=1000", timeout=30) as response:
            file.write_bytes(response.read())
    catalog = {r["path"][-18:-8]: r for r in json.loads(file.read_text())}
    print(f"Requested {len(windows):,} distinct windows on {len(tasks)} UTC dates; {len(catalog)} source dates", flush=True)
    priority = pd.read_parquet(OUT / "requested-alerts.parquet").query("arm in @PRIMARY")
    priority = priority.drop_duplicates(KEY).groupby("date").size().to_dict()
    jobs = list(tasks)
    jobs.sort(key=lambda job: (job[0] <= "2026-07-31", -priority.get(job[0], 0), job[0]))
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i, rec in enumerate(pool.map(lambda job: fetch_day(job[0], job[1], catalog.get(job[0])), jobs), 1):
            print(i, rec["day"], rec["status"], len(rec["windows"]), rec["rows"], flush=True)


if __name__ == "__main__":
    main()
