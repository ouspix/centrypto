"""Check archived mark and oracle observations around the ordered gate's path gaps."""

import argparse
import gzip
import json
import sqlite3
from collections import defaultdict

from run import HERE, file_hash, iso, save_json
from settings import MINUTE, ms
from source_data import DB


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--immutable", action="store_true", help="Read the checkpointed local archive if WAL read locks are unavailable")
    args = parser.parse_args()
    paths = HERE / "execution-audit.jsonl.gz"
    observed = defaultdict(list)
    closed = {}
    file = HERE / "final-trades.jsonl.gz"
    with gzip.open(file, "rt", encoding="utf-8") as stream:
        for line in stream:
            t = json.loads(line)
            if t["arm"] == "gate":
                closed[iso(t["decision"]),t["symbol"],t["mode"]] = t
    with gzip.open(paths, "rt", encoding="utf-8") as stream:
        for line in stream:
            p = json.loads(line)
            if p["stage"] != "final" or p["arm"] != "gate":
                continue
            key = p["decision"],p["symbol"],p["mode"]
            for start, end in p["gaps"]:
                for tick in range(ms(start),ms(end),MINUTE):
                    observed[p["symbol"],tick].append(key)
    oracle_hours = set()
    with gzip.open(paths,"rt",encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            for hour in row["funding_price_proxy_unobserved"]:
                oracle_hours.add((row["symbol"],ms(hour)))
    output = HERE/"mark-capture-check.json"
    database = DB.as_uri() + ("?mode=ro&immutable=1" if args.immutable else "?mode=ro")
    with sqlite3.connect(database,uri=True,timeout=8) as db:
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("BEGIN")
        index_query = ("SELECT source_key,revision,source_at FROM context INDEXED BY context_time "
                       "WHERE stream='market_snapshot' AND source_at>=? AND source_at<?")
        lo, hi = db.execute("SELECT min(source_at),max(source_at) FROM context "
                            "WHERE stream='market_snapshot'").fetchone()
        intervals = []
        for tick in sorted({t for _, t in observed.keys() | oracle_hours if lo-10*MINUTE<=t<=hi}):
            bound = tick + 10 * MINUTE
            if intervals and tick <= intervals[-1][1]:
                intervals[-1] = (intervals[-1][0],bound)
            else:
                intervals.append((tick,bound))
        windows = []
        for left,right in intervals:
            prior = db.execute("SELECT max(source_at) FROM context WHERE stream='market_snapshot' AND source_at<?",(left,)).fetchone()[0]
            after = db.execute("SELECT min(source_at) FROM context WHERE stream='market_snapshot' AND source_at>=?",(right,)).fetchone()[0]
            windows.append(dict(begin=iso(left),end=iso(right),
                                nearest_earlier=iso(prior) if prior is not None else None,
                                nearest_later=iso(after) if after is not None else None))
        samples = {}
        examined = 0
        unreadable = set()
        sql = ("SELECT captured_at,payload_gzip FROM context "
               "WHERE stream='market_snapshot' AND source_key=? AND revision=?")
        for left, right in intervals:
            for key, revision, source_at in db.execute(index_query,(left,right)).fetchall():
                try:
                    captured_at,payload = db.execute(sql,(key,revision)).fetchone()
                    outer = json.loads(gzip.decompress(payload))
                except (sqlite3.Error,ValueError,OSError):
                    unreadable.add(iso(source_at))
                    continue
                if outer.get("network") != "mainnet":
                    continue
                examined += 1
                for row in json.loads(outer["dataJson"])["instruments"]:
                    t, price = row.get("observedAt"), row.get("price")
                    if t is None or price is None or price <= 0:
                        continue
                    symbol = row["symbol"]
                    gap_tick = (symbol,t//MINUTE*MINUTE)
                    hour_tick = (symbol,t)
                    if gap_tick not in observed and hour_tick not in oracle_hours:
                        continue
                    basis = row.get("basisBps")
                    inferred_oracle = price/(1+basis/10000) if basis is not None and basis>-10000 else None
                    item = samples.setdefault((symbol,t),dict(symbol=symbol,observed_utc=iso(t),
                             archived_utc=iso(captured_at),source_utc=iso(source_at), mark_price=price,
                             oracle_from_mark_and_basis=inferred_oracle,gate_barrier_touches=[]))
                    for key in observed.get(gap_tick,[]):
                        trade = closed[key]
                        side = "stop" if price>=trade["stop"] else "target" if price<=trade["target"] else None
                        event = dict(decision=key[0],mode=key[2],barrier=side)
                        if side and event not in item["gate_barrier_touches"]:
                            item["gate_barrier_touches"].append(event)
        marks = sorted(samples.values(),key=lambda z:(z["observed_utc"],z["symbol"]))
        covered = {(s, t//MINUTE*MINUTE) for s,t in samples} & observed.keys()
        funded = {(r["symbol"],ms(r["observed_utc"])) for r in marks
                  if r["oracle_from_mark_and_basis"] is not None} & oracle_hours
        save_json(output,dict(source_range=[iso(lo),iso(hi)],mainnet_snapshots_read=examined,
                              immutable_checkpoint=args.immutable, searched_intervals=windows,
                              unreadable_source_timestamps=sorted(unreadable),
                              missing_trade_symbol_minutes=len(observed),with_mark_observation=len(covered),
                              missing_proxy_symbol_hours=len(oracle_hours),with_exact_timestamp_oracle=len(funded),
                              identified_barrier_touch_observations=sum(bool(z["gate_barrier_touches"]) for z in marks),
                              samples=marks,trade_audit_sha256=file_hash(paths),source=str(DB)))
    print(output.name,len(marks),"matched ticks",len(covered),"missing symbol-minutes",flush=True)


if __name__=="__main__":
    main()
