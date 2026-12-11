"""Capture historical public venue candles, local recorder trades and native fill streams."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import zlib
from urllib.request import Request, urlopen

import pandas as pd
import psycopg

from target_windows import ROOT, RT, OUT, HOUR, MIN, CUTOFF, dataset, missing, dump, sha

URL="https://api.hyperliquid.xyz/info"
FIELDS=["coin","event_ms","price","size","trade_id","seq"]

def write_tape(path, df, metadata):
    tmp=path.with_suffix(".tmp.parquet")
    df.to_parquet(tmp,index=False)
    tmp.replace(path)
    dump(path.with_suffix(".json"),dict(**metadata,rows=len(df),sha256=sha(path),
                                       fetched_utc=pd.Timestamp.now(tz="UTC").isoformat()))

def candles(job):
    symbol,start,interval,span=job
    path=OUT/f"official-{symbol}-{start}-{interval}.json"
    if path.exists() and "rows" in json.loads(path.read_text()):
        return
    request=dict(type="candleSnapshot",req=dict(coin=symbol,interval=interval,startTime=start,endTime=start+span-1))
    try:
        req=Request(URL,data=json.dumps(request).encode(),headers={"Content-Type":"application/json"})
        with urlopen(req, timeout=16) as res: raw=json.load(res)
        assert isinstance(raw,list)
        rows=[r for r in raw if r["s"]==symbol and r["i"]==interval and r["t"]==start and r["T"]==start+span-1]
        assert len(rows)<=1
        data=dict(rows=rows,received_rows=len(raw))
    except (OSError,ValueError,AssertionError) as error:
        data=dict(error=str(error))
    dump(path,dict(url=URL,request=request,retrieved_utc=pd.Timestamp.now(tz="UTC").isoformat(),**data))

def recorder(jobs):
    passfile=RT/"db/pgpass"
    host,port,dbname,user,_=next(line.split(":",4) for line in passfile.read_text().splitlines()
                                 if line.split(":",4)[2]=="ordered_shadow")
    with psycopg.connect(host=host,port=port,dbname=dbname,user=user,passfile=str(passfile),connect_timeout=8,
                         options="-c default_transaction_read_only=on -c statement_timeout=45000") as db:
        with db.cursor() as cur:
            cur.execute("set transaction isolation level repeatable read read only")
            for symbol,start in jobs:
                path=OUT/f"recorder-{symbol}-{start}.parquet"
                if path.exists() and path.with_suffix(".json").exists():
                    continue
                cur.execute("""select event_ms,received_ms,payload from public_market.observation
                               where source='hl_trade' and symbol=%s and event_ms >= %s and event_ms < %s
                               order by event_ms,received_ms,fingerprint""",(symbol,start,start+5*MIN))
                rows=[]
                for seq,(tm,received,blob) in enumerate(cur.fetchall()):
                    obs=json.loads(zlib.decompress(blob))
                    assert obs["coin"]==symbol and int(obs["time"])==tm
                    rows.append((symbol,tm,float(obs["px"]),float(obs["sz"]),int(obs["tid"]),seq,received))
                write_tape(path,pd.DataFrame(rows,columns=FIELDS+["received_ms"]),dict(
                    source="ordered_shadow.public_market.observation/hl_trade",symbol=symbol,start=start,end=start+5*MIN))
                print("recorder",symbol,start,len(rows),flush=True)

def sqd(job):
    symbol,start=job
    sys.path.insert(0,str(ROOT/"reports/dsp-movement-trade-clock"))
    import portal
    path=OUT/f"sqd-{symbol}-{start}.parquet"
    if path.exists() and path.with_suffix(".json").exists():return
    try:
        rows,proof=portal.download_window(start,[symbol],duration=5*MIN)
        write_tape(path,pd.DataFrame(rows,columns=FIELDS),dict(source=portal.PORTAL+"/stream",symbol=symbol,
                   start=start,end=start+5*MIN,**proof))
    except (OSError,ValueError,AssertionError,KeyError) as e:
        dump(path.with_suffix(".json"),dict(source=portal.PORTAL+"/stream",error=repr(e),start=start,symbol=symbol,
                                              retrieved_utc=pd.Timestamp.now(tz="UTC").isoformat()))
    print("SQD",symbol,start,path.exists(),flush=True)

def main(task):
    jobs=missing(dataset())
    buckets=sorted(set((s,t//(5*MIN)*(5*MIN)) for s,t in jobs))
    if task=="recorder":recorder(buckets);return
    if task=="official":
        requests=sorted(set((s,t//span*span,interval,span) for s,t in jobs
                            for interval,span in (("1m",MIN),("5m",5*MIN),("1h",HOUR)) if t//span*span+span<=CUTOFF))
        with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(candles,requests))
    else:
        with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(sqd,buckets))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("task",choices=["official","recorder","sqd"])
    main(p.parse_args().task)
