"""Recover post-Reservoir native HyperCore windows from the public SQD Portal."""
import gzip
import json
import time
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from trade_input import OUT, sha
from warning_data import MIN

PORTAL = "https://portal.sqd.dev/datasets/hyperliquid-fills"
CACHE = OUT / "portal"
PERIOD = 5 * MIN
COLUMNS = ["coin", "event_ms", "price", "size", "trade_id", "seq"]


def get_json(url, payload=None):
    args = ["curl", "-sS", "--max-time", "22", "-w", "\n%{http_code}", url]
    data = None
    if payload is not None:
        args += ["-H", "Content-Type: application/json", "--data-binary", "@-"]
        data = json.dumps(payload).encode()
    for attempt in range(3):
        response = subprocess.run(args, input=data, capture_output=True)
        body, _, code = response.stdout.rpartition(b"\n")
        if response.returncode == 0 and code == b"200":
            return [json.loads(v) for v in body.splitlines() if v] if payload else json.loads(body)
        if code not in (b"000", b"429", b"500", b"502", b"503", b"504", b"529", b""):
            break
        time.sleep(1.0 + attempt * 2)
    raise OSError(f"SQD HTTP {code.decode()}: {body[:150].decode(errors='replace')}")


def block_at(t):
    return int(get_json(f"{PORTAL}/timestamps/{t // 1000}/block")["block_number"])


def download_window(origin, symbols, duration=PERIOD):
    lo = block_at(origin - 8000)
    hi = block_at(origin + duration + 8000)
    assert 0 < hi - lo < 30000
    query_fields = dict(block={"number": True, "timestamp": True},
                        fill={k: True for k in ("time", "tid", "coin", "px", "sz", "crossed")})
    queries = []
    for extension in range(3):
        cursor = lo
        rows = []
        last_h = None
        first_t = last_t = None
        while cursor <= hi:
            q = dict(type="hyperliquidFills", fromBlock=cursor, toBlock=min(cursor+1999, hi),
                     includeAllBlocks=True, fields=query_fields, fills=[{"coin": symbols}])
            data = get_json(f"{PORTAL}/stream", q)
            queries.append([cursor, q["toBlock"]])
            if not data:
                raise ValueError(f"No headers at {cursor}")
            for block in data:
                h = int(block["header"]["number"])
                t = int(block["header"]["timestamp"])
                if first_t is None:
                    first_t = t
                    assert h == cursor
                if last_h is not None:
                    assert h == last_h + 1 and t >= last_t
                last_h, last_t = h, t
                if origin <= t < origin + duration:
                    for m, f in enumerate(block.get("fills", ())):
                        if f.get("crossed") and f["coin"] in symbols:
                            assert t == int(f["time"])
                            rows.append((f["coin"], t, float(f["px"]), float(f["sz"]),
                                         f["tid"], h * 100000 + m))
            assert cursor <= last_h <= q["toBlock"]
            cursor = last_h + 1
        if first_t < origin and last_t >= origin + duration:
            return rows, dict(first_timestamp=first_t, last_timestamp=last_t,
                              first_block=lo, last_block=last_h, queries=queries)
        spacing = max(15, (last_t - first_t) / (hi - lo))
        if first_t >= origin:
            lo -= int((first_t - origin + 10000) / spacing) + 10
        if last_t < origin + duration:
            hi += int((origin + duration - last_t + 10000) / spacing) + 10
    raise ValueError("Block timestamps do not bracket the desired window")


def fetch(job):
    origin, group = job
    symbols = sorted(group.symbol.unique())
    receipt = CACHE / f"{origin}.json"
    out = CACHE / f"{origin}.parquet"
    if receipt.exists():
        r = json.loads(receipt.read_text())
        if r["status"] == "fetched":
            assert symbols == r["symbols"] and sha(out) == r["sha256"]
            return r
    r = dict(origin=int(origin), symbols=symbols, source=f"{PORTAL}/stream")
    try:
        rows, evidence = download_window(int(origin), symbols)
        # HyperCore perps on the native dex have exact unprefixed market symbols.
        d = pd.DataFrame(rows, columns=COLUMNS).assign(
            dex="hyperliquid", asset_class="perp", quote_symbol="USDC")
        d.to_parquet(out.with_suffix(".partial"), index=False, compression="zstd")
        out.with_suffix(".partial").replace(out)
        r.update(**evidence, status="fetched", sha256=sha(out), rows=len(d))
    except (OSError, ValueError, AssertionError, KeyError) as e:
        r.update(status="fetch_error", error=repr(e)[:250], rows=0)
    r["retrieved_utc"] = pd.Timestamp.now(tz="UTC").isoformat()
    receipt.write_text(json.dumps(r, indent=2) + "\n")
    return r


def main():
    CACHE.mkdir(exist_ok=True, parents=True)
    windows = pd.read_csv(OUT / "request-windows.csv")
    use = windows[windows.date.gt("2026-11-17") & ~windows.exact_cross & ~windows.conflict]
    # Prioritize the fixed comparison; preserve the same source eligibility
    # rules for each arm. The remainder is the next deterministic batch.
    links = pd.read_parquet(OUT / "requested-alerts.parquet")
    primary = set(links.loc[links.arm.isin(["patterns", "price_all_large"]), "origin"])
    jobs = list(use.groupby("origin"))
    jobs.sort(key=lambda pair: (pair[0] not in primary, pair[0]))
    print(f"Portal fallback for {len(jobs)} windows", flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i, r in enumerate(pool.map(fetch, jobs), 1):
            print(i, r["origin"], r["status"], r["rows"], r.get("error", ""), flush=True)


if __name__ == "__main__":
    main()
