"""Retry a frozen singleton first-hit minute without requesting irrelevant minutes."""
import json
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from portal import COLUMNS, PORTAL, download_window
from trade_input import OUT, sha
from warning_data import MIN

DEST = OUT / "portal-minutes"


def fetch(job):
    minute, group = job
    symbols = sorted(group.symbol.unique())
    shot = DEST / f"{minute}.json"
    out = DEST / f"{minute}.parquet"
    if shot.exists():
        r = json.loads(shot.read_text())
        if r["status"] == "fetched":
            assert sha(out) == r["sha256"]
            return r
    r = dict(minute=int(minute), symbols=symbols, source=f"{PORTAL}/stream")
    try:
        rows, evidence = download_window(int(minute), symbols, duration=MIN)
        d = pd.DataFrame(rows, columns=COLUMNS).assign(
            dex="hyperliquid", asset_class="perp", quote_symbol="USDC")
        d.to_parquet(out.with_suffix(".partial"), index=False, compression="zstd")
        out.with_suffix(".partial").replace(out)
        r.update(**evidence, status="fetched", sha256=sha(out), rows=len(d))
    except (OSError, ValueError, AssertionError, KeyError) as e:
        r.update(status="fetch_error", error=repr(e)[:250], rows=0)
    r["retrieved_utc"] = pd.Timestamp.now(tz="UTC").isoformat()
    shot.write_text(json.dumps(r, indent=2) + "\n")
    return r


def main():
    DEST.mkdir(exist_ok=True, parents=True)
    windows = pd.read_csv(OUT / "request-windows.csv")
    use = windows[windows.date.gt("2026-11-17") & windows.date.lt("2026-12-01")
                  & ~windows.exact_cross & ~windows.conflict & windows.first_hit_mask.isin([1, 2, 4, 8, 16])]
    complete = {int(p.stem) for p in (OUT / "portal").glob("*.parquet")}
    use = use[~use.origin.isin(complete)].copy()
    use["minute"] = use.origin + use.first_hit_mask.map({1: 0, 2: 1, 4: 2, 8: 3, 16: 4}) * MIN
    print(f"Retrying {len(use)} singleton candidate windows", flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        for i, r in enumerate(pool.map(fetch, use.groupby("minute")), 1):
            print(i, r["minute"], r["status"], r["rows"], flush=True)


if __name__ == "__main__":
    main()
