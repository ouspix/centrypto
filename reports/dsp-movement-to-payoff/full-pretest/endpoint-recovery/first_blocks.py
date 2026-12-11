"""Identify the first eligible print by bracketing the deadline, including all tied blocks."""
import json
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
from target_windows import dataset, missing, OUT, MIN
from native_blocks import request, URL
from collect_native import FIELDS, write_tape

def recover(job):
    symbol,start,offset=job
    out=OUT/f"prefix-{symbol}-{start}-{offset}.parquet"
    if out.exists() and out.with_suffix(".json").exists():return
    heads=[]
    for p in (OUT/"header-cache").glob("*-headers.json"):
        for b in json.loads(p.read_bytes()):
            h=b["header"]
            if start-60000<=h["timestamp"]<=start:heads.append((h["timestamp"],h["number"]))
    if not heads:return
    t,lo=max(heads)
    cursor=lo;ts=t;first=None;rows=[];queries=[]; last_h=None
    while ts<start+MIN and (first is None or ts<=first):
        hi=cursor+127
        data=request(cursor,hi,symbol)
        assert data
        queries.append([cursor,hi])
        for b in data:
            h=b["header"]
            assert h["number"]==cursor and h["timestamp"]>=ts
            if last_h is None: assert h["timestamp"]==t
            ts=h["timestamp"];last_h=cursor;cursor+=1
            if start<=ts<start+MIN:
                for m,f in enumerate(b.get("fills",[])):
                    if f["crossed"] and f["coin"]==symbol:
                        assert ts==int(f["time"])
                        rows.append((symbol,ts,float(f["px"]),float(f["sz"]),int(f["tid"]),100000*last_h+m))
                        if first is None and ts>=start+offset:first=ts
    assert t<start+offset and (ts>=start+MIN or (first is not None and ts>first))
    write_tape(out,pd.DataFrame(rows,columns=FIELDS),dict(source=URL,symbol=symbol,start=start,
               end=start+MIN,offset=offset,first_timestamp=t,last_timestamp=ts,first_block=lo,
               last_block=last_h,queries=queries,first_eligible=first))
    print("first native block",symbol,start,first,flush=True)
if __name__=="__main__":
    df=dataset();jobs=[]
    for s,t in missing(df):
        if s=="PUMP" and t>1795000000000:
            offset=2000 if ((df.symbol==s)&(df.origin==t)).any() else 0
            jobs.append((s,t,offset))
    with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(recover,jobs))
