"""Fetch complete native five-minute slices using archived block-height anchors."""
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import subprocess
import time
import pandas as pd
from target_windows import ROOT, RT, OUT, MIN, dataset, missing
from collect_native import FIELDS, write_tape

URL="https://portal.sqd.dev/datasets/hyperliquid-fills/stream"

def request(lo,hi,symbol=None):
    cache=OUT/"header-cache"
    cache.mkdir(exist_ok=True)
    file=cache/f"{lo}-{hi}-{symbol or 'headers'}.json"
    if file.exists():return json.loads(file.read_bytes())
    fields={"block":{"number":True,"timestamp":True}}
    q=dict(type="hyperliquidFills",fromBlock=lo,toBlock=hi,includeAllBlocks=True,fields=fields)
    if symbol:
        fields["fill"]={k:True for k in ("time","tid","coin","px","sz","crossed")}
        q["fills"]=[{"coin":[symbol]}]
    for wait in (0,3,7,12,20,30,30,35,45,45):
        if wait:time.sleep(wait)
        p=subprocess.run(["curl","-sS","--max-time","32","-w","\n%{http_code}",URL,
                          "-H","Content-Type: application/json","--data-binary","@-"],
                         input=json.dumps(q).encode(),capture_output=True)
        body,_,code=p.stdout.rpartition(b"\n")
        if code==b"200":
            data=[json.loads(v) for v in body.splitlines() if v]
            if data:
                tmp=file.with_suffix(".tmp")
                tmp.write_text(json.dumps(data,separators=(",",":")))
                tmp.replace(file)
            return data
        if code==b"429":
            raise OSError("429: public source throttled")
    raise OSError("SQD HTTP "+code.decode(errors="replace"))

def anchors(start):
    vals=set()
    for folder in ("joint-clock/portal","joint-clock/blocks","joint-clock/blocks/second-pass",
                   "movement-trade-clock/portal","movement-trade-clock/portal-minutes","joint-clock/short-clock-blocks"):
        for p in (RT/folder).glob("*.json"):
            if not p.name[:13].isdigit() or abs(int(p.name[:13])-start)>4*86400000:continue
            rec=json.loads(p.read_bytes())
            if "first_block" in rec:
                vals.update((rec[a+"_timestamp"],rec[a+"_block"]) for a in ("first","last"))
    return sorted(vals)

def fetch(job):
    symbol,start=job
    out=OUT/f"chain-{symbol}-{start}.parquet"
    if out.exists() and out.with_suffix(".json").exists():return
    try:
        known=anchors(start)
        if not known:raise ValueError("no local block anchors within four days")
        # Use interpolated heights as hints only. Verify each header against the source.
        seek=start-5000
        for attempt in range(10):
            t,h=min(known,key=lambda x:abs(x[0]-seek))
            if start-18000<=t<start:
                cursor=h
                break
            j=bisect_left(known,(seek,0))
            slope=(known[j][1]-known[j-1][1])/(known[j][0]-known[j-1][0]) if 0<j<len(known) else 1/72
            height=int(h+(seek-t)*slope)
            header=request(height,height)[0]["header"]
            assert header["number"]==height
            known=sorted(set(known)|{(int(header["timestamp"]),height)})
        else:raise ValueError("failed to locate starting height")
        first_h=cursor; prior=None; first=None; rows=[]; queries=[]
        while prior is None or prior[1]<start+5*MIN:
            batch=request(cursor,cursor+499,symbol)
            assert batch and cursor-first_h<20000
            queries.append([cursor,cursor+499])
            for b in batch:
                h=int(b["header"]["number"]); ts=int(b["header"]["timestamp"])
                assert h==cursor and (prior is None or ts>=prior[1]);cursor+=1
                if first is None:first=ts
                prior=(h,ts)
                if start<=ts<start+5*MIN:
                    for m,f in enumerate(b.get("fills",[])):
                        if f.get("crossed") and f["coin"]==symbol:
                            assert int(f["time"])==ts
                            rows.append([symbol,ts,float(f["px"]),float(f["sz"]),int(f["tid"]),100000*h+m])
        assert first<start and prior[1]>=start+5*MIN
        write_tape(out,pd.DataFrame(rows,columns=FIELDS),dict(source=URL,symbol=symbol,start=start,
                   end=start+5*MIN,first_block=first_h,last_block=prior[0],first_timestamp=first,
                   last_timestamp=prior[1],queries=queries))
        print("verified blocks",symbol,start,len(rows),flush=True)
    except (OSError,ValueError,AssertionError,KeyError,IndexError) as e:
        from target_windows import dump
        dump(out.with_suffix(".json"),dict(symbol=symbol,start=start,error=repr(e),source=URL))
        print("unavailable",symbol,start,repr(e),flush=True)

if __name__=="__main__":
    jobs=sorted({(s,t//(5*MIN)*(5*MIN)) for s,t in missing(dataset())},
                key=lambda x:(not (x[0]=="PUMP" and x[1]>1795000000000),x))
    import sys
    if "--pump" in sys.argv:jobs=[j for j in jobs if j[0]=="PUMP" and j[1]>1795000000000]
    with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(fetch,jobs))
