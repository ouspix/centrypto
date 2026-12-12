"""Recover remaining endpoint gaps for original-clock primary decisions from native hours."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from shutil import copyfile
from urllib.request import Request,urlopen

import numpy as np
import pandas as pd

from experiment import FOLDS,H,MIN,ROOT,RUN,ar
from endpoints import RAW,pick,raw_day,reconcile
from target_tools import digest,write_json
import strict_dense as st

HOUR=60*MIN
DEST=RUN/"primary-recovery"
URL="https://api.hyperliquid.xyz/info"

def candle(coin,hour):
    file=DEST/f"{coin}-{hour}-1h.json"
    if file.exists():
        r=json.loads(file.read_bytes())
        if "candle" in r:return r["candle"]
    q=dict(type="candleSnapshot",req=dict(coin=coin,interval="1h",startTime=hour,endTime=hour+HOUR-1))
    try:
        req=Request(URL,data=json.dumps(q).encode(),headers={"Content-Type":"application/json"})
        with urlopen(req,timeout=12) as res:
            rows=json.load(res)
        want=[r for r in rows if r["s"]==coin and r["i"]=="1h" and r["t"]==hour and r["T"]==hour+HOUR-1]
        assert len(want)<=1
        bar=want[0] if want else None
        write_json(file,dict(source=URL,request=q,candle=bar,retrieved_utc=pd.Timestamp.now(tz="UTC").isoformat()))
        return bar
    except (OSError,ValueError) as err:
        write_json(file,dict(source=URL,request=q,error=str(err)))
        return None

def plan(ledger,sensitivity=False):
    base=(ledger.reserve=="period_end")&(ledger.slippage==5.)&ledger.policy.eq("network")
    if sensitivity:
        core=ledger.arm.isin(["J0","J1"])
        use=(core & ledger.hurdle.eq(5)) | ledger.schedule.eq("original")
    else:
        use=ledger.schedule.eq("original") & ledger.latency.eq(2)
    f=ledger[base&use]
    a=f[f.status.eq("unknown_entry") | f.entry_status.isin(["missing","conflict"])]
    # Only admitted orders with a missing leg can change the known account.
    a=a[a.status.str.startswith("unknown")]
    b=f[f.status.eq("unknown_exit") | f.exit_status.isin(["missing","conflict"])]
    b=b[b.status.str.startswith("unknown")]
    out=pd.concat([a[["coin","origin"]].assign(minute=a.origin,offset=a.latency),
                   b[["coin","origin"]].assign(minute=b.origin+H[b.h]*MIN,offset=0)])
    out=out[["coin","minute","offset"]].drop_duplicates()
    out["coin"]=np.asarray(ar.COINS)[out.coin.to_numpy(int)]
    out["hour"]=out.minute//HOUR*HOUR
    out["date"]=pd.to_datetime(out.minute,unit="ms",utc=True).dt.strftime("%Y-%m-%d")
    return out.sort_values(["date","hour","coin","minute"])

def build(fold,sensitivity=False):
    DEST.mkdir(exist_ok=True)
    tape=RUN/f"{fold}-account-ledger.parquet"
    need=plan(pd.read_parquet(tape),sensitivity)
    name=fold+"-sensitivity" if sensitivity else fold
    base=RUN/f"{fold}-endpoints.parquet"
    archive=RUN/f"{fold}-account-ledger-unamended.parquet"
    if not archive.exists():
        copyfile(tape,archive)
    if not len(need):
        print(fold,"no admitted primary gaps",flush=True)
        return
    need.to_csv(DEST/f"{name}-request.csv",index=False)
    raw=pd.Index([p.stem for p in RAW.glob("*.parquet")])
    eligible=need[need.date.isin(raw)&(need.hour+HOUR<=ar.END)]
    jobs=list(eligible[["coin","hour"]].drop_duplicates().itertuples(index=False,name=None))
    with ThreadPoolExecutor(max_workers=2) as pool:
        bars=dict(zip(jobs,pool.map(lambda r:candle(*r),jobs)))
    cat=st.print_extract.read_catalog()
    counts=[]
    receipt={}
    for day,sub in eligible.groupby("date"):
        keys=[]
        for coin,hour in sub[["coin","hour"]].drop_duplicates().itertuples(index=False,name=None):
            if bars[coin,hour] is not None:
                keys.extend((t,coin) for t in range(int(hour),int(hour+HOUR),MIN))
        if not keys:continue
        obs,meta=raw_day(day,pd.DataFrame(keys,columns=["minute","coin"]),cat,cache_tag="primary-hours")
        receipt[day]=meta
        for (coin,hour),g in sub.groupby(["coin","hour"]):
            bar=bars[coin,hour]
            if bar is None:continue
            groups=[obs[t,coin] for t in range(hour,hour+HOUR,MIN) if (t,coin) in obs]
            if not groups:continue
            full=pd.concat(groups)
            if (not full.paired.all() or full.trade_id.duplicated().any()
                or not reconcile(full,[float(bar[key]) for key in "ohlcv"],bar["n"])):continue
            for r in g.itertuples():
                q=obs.get((r.minute,coin))
                seg=(np.array([],dtype=int),np.array([],dtype=float),np.array([],dtype=int)) if q is None else (
                    q.event_ms.to_numpy("int64"),q.price.to_numpy("float64"),q.trade_id.to_numpy("int64"))
                # Save all three clocks for this verified minute.
                for offset in (0,2,10):
                    counts.append((r.minute,coin,offset,*pick(seg,r.minute,offset),"native_verified_hour"))
    out=DEST/f"{name}-amendments.parquet"
    frame=pd.DataFrame(counts,columns=["minute","symbol","offset","status","time","low","high","source"])
    frame=frame.drop_duplicates()
    assert not frame.duplicated(["minute","symbol","offset"]).any()
    frame.to_parquet(out,index=False)
    write_json(out.with_suffix(".json"),dict(base=digest(base),source_ledger=digest(tape),raw=receipt,sha256=digest(out),
               all_requests=len(need),no_raw_archive=int((~need.date.isin(raw)).sum())))
    print(fold,"priority requests",len(need),"accepted minute clocks",len(frame),flush=True)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("fold",choices=FOLDS)
    cli.add_argument("--sensitivity",action="store_true")
    args=cli.parse_args()
    build(args.fold,args.sensitivity)
