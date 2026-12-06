"""Isolated native archive requests. Preserve every earlier study's cache."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
from plan import CACHE, CLOCK, OUT
import trade_input
import portal
import tardis_sample
import ironflow


def fetch(kind):
    w = pd.read_parquet(OUT/"windows.parquet").query("requestable")
    if kind=="reservoir":
        trade_input.CACHE = CACHE
        CACHE.mkdir(exist_ok=True)
        catalog = {r["path"][-18:-8]:r for r in json.loads((CLOCK/"source-catalog.json").read_text())}
        jobs = [(d,g,catalog[d]) for d,g in w.groupby("date") if d in catalog]
        fn = lambda job: trade_input.fetch_day(*job)
        workers = 5
    elif kind=="sqd":
        portal.CACHE = OUT/"portal"
        portal.CACHE.mkdir(exist_ok=True)
        jobs = list(w[w.date.gt("2026-11-17")].groupby("origin"))
        fn, workers = portal.fetch, 3
    elif kind=="ironflow":
        ironflow.DEST = OUT/"ironflow"
        ironflow.DEST.mkdir(exist_ok=True)
        catalog = {r["path"][-18:-8]:r for r in json.loads((CLOCK/"ironflow/catalog.json").read_text())}
        jobs = [(d,g,catalog[d]) for d,g in w.groupby("date") if d in catalog]
        fn, workers = ironflow.fetch, 3
    else:
        tardis_sample.DEST = OUT/"tardis"
        tardis_sample.DEST.mkdir(exist_ok=True)
        jobs = [(s,set(g.origin)) for s,g in w[w.date.eq("2026-12-01")].groupby("symbol")]
        fn, workers = tardis_sample.fetch, 3
    print(kind,len(jobs),"requests",flush=True)
    receipts=[]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i,r in enumerate(pool.map(fn,jobs),1):
            receipts.append(r)
            print(i, r.get("day",r.get("origin",r.get("symbol"))),r["status"],r.get("rows",0),flush=True)
    if kind=="tardis":
        (tardis_sample.DEST/"receipts.json").write_text(json.dumps(receipts,indent=2)+"\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("kind",choices=["reservoir","sqd","tardis","ironflow"])
    fetch(parser.parse_args().kind)
