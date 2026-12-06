"""Use the documented free December 1 trade files for the terminal partial day."""
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from trade_input import OUT, sha

URL = "https://datasets.tardis.dev/v1/hyperliquid/trades/2026/12/01"
DEST = OUT / "tardis"


def fetch(job):
    symbol, keys = job
    source = f"{URL}/{symbol}.csv.gz"
    file = DEST / f"{symbol}.csv.gz"
    if not file.exists():
        temp = file.with_suffix(".temporary")
        ret = subprocess.run(["curl", "-fsSL", "--retry", "1", "--max-time", "25", "-o",
                              str(temp), source], capture_output=True)
        if ret.returncode:
            return dict(symbol=symbol, source=source, status="fetch_error",
                        error=ret.stderr.decode(errors="replace")[:200])
        temp.replace(file)
    raw = pd.read_csv(file)
    assert raw.exchange.eq("hyperliquid").all() and raw.symbol.eq(symbol).all()
    raw["event_ms"] = raw.timestamp // 1000
    assert (raw.timestamp % 1000).eq(0).all()
    raw["origin"] = raw.event_ms // 300000 * 300000
    chosen = raw[raw.origin.isin(keys)].copy()
    chosen["seq"] = chosen.index
    chosen = chosen.rename(columns={"symbol": "coin", "id": "trade_id", "amount": "size"})
    chosen = chosen.assign(dex="hyperliquid", asset_class="perp", quote_symbol="USDC")
    t = DEST / f"{symbol}.parquet"
    chosen[["origin", "coin", "event_ms", "price", "size", "trade_id", "seq",
            "dex", "asset_class", "quote_symbol"]].to_parquet(t, index=False, compression="zstd")
    return dict(symbol=symbol, source=source, status="fetched", rows=len(chosen),
                raw_sha256=sha(file), selected_sha256=sha(t),
                retrieved_utc=pd.Timestamp.now(tz="UTC").isoformat())


def main():
    DEST.mkdir(exist_ok=True, parents=True)
    windows = pd.read_csv(OUT / "request-windows.csv")
    use = windows[windows.date.eq("2026-12-01")]
    with ThreadPoolExecutor(max_workers=4) as pool:
        evidence = list(pool.map(fetch, [(s, set(g.origin)) for s, g in use.groupby("symbol")]))
    (DEST / "receipts.json").write_text(json.dumps(evidence, indent=2) + "\n")
    for row in evidence:
        print(row["symbol"], row["status"], row.get("rows", row.get("error")))


if __name__ == "__main__":
    main()
