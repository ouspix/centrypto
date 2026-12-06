"""Recover complete native hours for sparse windows and match venue OHLCV plus trade count."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import time
from urllib.request import Request, urlopen
import numpy as np
import pandas as pd

from plan import CLOCK, OUT, PERIOD
from trade_input import fetch_day, sha
import trade_input
from exact_replay import match_ohlcv
from benchmark import CUTOFF

HOUR=12*PERIOD
DEST=OUT/"hours"
URL="https://api.hyperliquid.xyz/info"


def plan_hours():
    # The first pre-Nov18 pass is final for these dates; it never consults model choices.
    a=pd.read_parquet(OUT/"amendments-early.parquet")
    g=a[~a.accepted].copy()
    g["hour"]=g.origin//HOUR*HOUR
    hours=g[["hour","symbol","date"]].drop_duplicates().sort_values(["date","hour","symbol"])
    assert (hours.hour+HOUR<=CUTOFF).all()
    return hours


def candles(sym,hours):
    file=DEST/f"official-{sym}.json"
    req=dict(type="candleSnapshot",req=dict(coin=sym,interval="1h",startTime=int(hours.hour.min()),
                                             endTime=int(hours.hour.max()+HOUR-1)))
    if file.exists():
        r=json.loads(file.read_text())
        assert r["request"]==req
        return r["rows"]
    for attempt in range(3):
        try:
            with urlopen(Request(URL,data=json.dumps(req).encode(),headers={"Content-Type":"application/json"}),timeout=23) as response:
                data=json.load(response)
            break
        except OSError:
            if attempt==2:
                raise
            time.sleep(2**attempt)
    assert all(r["s"]==sym and r["i"]=="1h" and r["T"]==r["t"]+HOUR-1 and r["t"]%HOUR==0 for r in data)
    assert len({r["t"] for r in data})==len(data)
    file.write_text(json.dumps(dict(request=req,source=URL,retrieved_utc=pd.Timestamp.now(tz="UTC").isoformat(),
                                    rows=data),separators=(",",":"))+"\n")
    return data


def fetch():
    DEST.mkdir(exist_ok=True)
    hours=plan_hours()
    hours.to_parquet(DEST/"requests.parquet",index=False)
    for sym,g in hours.groupby("symbol"):
        candles(sym,g)
    windows=hours.merge(pd.DataFrame({"offset":np.arange(12)*PERIOD}),how="cross")
    windows["origin"]=windows.hour+windows.offset
    files={r["path"][-18:-8]:r for r in json.loads((CLOCK/"source-catalog.json").read_text())}
    trade_input.CACHE=DEST
    jobs=[(d,g,files[d]) for d,g in windows.groupby("date")]
    with ThreadPoolExecutor(max_workers=5) as pool:
        for i,r in enumerate(pool.map(lambda j:fetch_day(*j),jobs),1):
            print(i,r["day"],r["status"],r["rows"],flush=True)


def validate_hours():
    w=plan_hours()
    official={}
    for sym,_ in w.groupby("symbol"):
        path=DEST/f"official-{sym}.json"
        if path.is_file():
            for r in json.loads(path.read_text())["rows"]:
                official[r["t"],sym]=[float(r[k]) for k in ("o","h","l","c","v","n")]
    results=[]
    for day,part in w.groupby("date"):
        path=DEST/f"{day}.json"
        r=json.loads(path.read_text()) if path.is_file() else {}
        sources={}
        if r.get("status")=="fetched":
            file=path.with_suffix(".parquet")
            assert sha(file)==r["selected_sha256"]
            df=pd.read_parquet(file)
            df["hour"]=df.origin//HOUR*HOUR
            sources=dict(tuple(df.groupby(["hour","coin"])))
        for b in part.itertuples():
            key=(b.hour,b.symbol)
            t=sources.get(key)
            agg=official.get(key)
            state="hour_fills_missing"
            if t is not None:
                t=t.sort_values(["event_ms","seq"])
                identity=(t.trade_id.notna().all() and not t.trade_id.duplicated().any() and
                          t.dex.eq("hyperliquid").all() and t.asset_class.eq("perp").all() and
                          t.quote_symbol.eq("USDC").all() and (t[["price","size"]]>0).all().all() and
                          np.isfinite(t[["price","size"]]).all().all() and
                          t.event_ms.between(b.hour,b.hour+HOUR-1).all())
                state="official_candle_missing" if agg is None else (
                    "verified" if identity and len(t)==agg[5] and match_ohlcv(t,agg[:5]) else "hour_mismatch")
            results.append(dict(date=day,hour=b.hour,symbol=b.symbol,state=state,
                official_count=None if agg is None else int(agg[5]),rows=0 if t is None else len(t),
                digest=r.get("selected_sha256","")))
    result=pd.DataFrame(results)
    result.to_parquet(DEST/"validated.parquet",index=False)
    print(result.state.value_counts(),flush=True)


if __name__=="__main__":
    args=argparse.ArgumentParser()
    args.add_argument("step",choices=["fetch","validate"])
    (fetch if args.parse_args().step=="fetch" else validate_hours)()
