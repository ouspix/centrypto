"""Recover original-clock missing native fill prefixes from HyperCore's public archive."""
import argparse
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
import pandas as pd

from experiment import MIN,ROOT,RUN
from target_tools import digest,write_json
from endpoints import pick

sys.path.insert(0,str(ROOT/"reports/dsp-movement-to-payoff/full-pretest/endpoint-recovery"))
from native_blocks import anchors,URL

DEST=RUN/"primary-recovery/block-responses"
OFFSETS=(0,2,10)

def query(a,b,coin=None,attempts=4):
    f=DEST/f"{a}-{b}-{coin or 'headers'}.json"
    if f.exists():return json.loads(f.read_bytes()),str(f.relative_to(ROOT)),digest(f)
    fields={"block":{"number":True,"timestamp":True}}
    q=dict(type="hyperliquidFills",fromBlock=a,toBlock=b,includeAllBlocks=True,fields=fields)
    if coin is not None:
        q["fills"]=[{"coin":[coin]}]
        fields["fill"]={k:True for k in ("time","tid","coin","px","sz","crossed")}
    for delay in (0,3,7,15)[:attempts]:
        if delay:time.sleep(delay)
        res=subprocess.run(["curl","-sS","--max-time","18","-w","\n%{http_code}",URL,
             "-H","Content-Type: application/json","--data-binary","@-"],
             input=json.dumps(q).encode(),capture_output=True)
        body,_,status=res.stdout.rpartition(b"\n")
        if status==b"200":
            rows=[json.loads(line) for line in body.splitlines() if line]
            if rows:
                write_json(f,rows)
                return rows,str(f.relative_to(ROOT)),digest(f)
        if status in (b"401",b"403",b"429"):
            break
    raise OSError("SQD HTTP "+status.decode(errors="replace"))

def one(job):
    coin,minute=job
    known=anchors(minute)
    target=minute-3000
    hashes={}
    try:
        if not known:raise ValueError("No previous bracketing block anchors")
        for _ in range(9):
            nearest=min(known,key=lambda x:abs(x[0]-target))
            ts,height=nearest
            if minute-12000<=ts<minute:break
            j=bisect_left(known,(target,0))
            slope=(known[j][1]-known[j-1][1])/(known[j][0]-known[j-1][0]) if 0<j<len(known) else 1/72
            estimate=int(height+(target-ts)*slope)
            for step in (0,-48,32,-90):
                try:
                    d,name,sha=query(estimate+step,estimate+step,attempts=1)
                    estimate+=step
                    break
                except OSError as err:
                    if "529" not in str(err):raise
            else:
                d,name,sha=query(estimate,estimate)
            hashes[name]=sha
            head=d[0]["header"]
            assert head["number"]==estimate
            known=sorted(set(known)|{(head["timestamp"],estimate)})
        else:raise ValueError("Cannot bracket requested minute")
        start=height
        first={}
        data=[]
        last_ts=ts
        cursor=height
        for _ in range(18):
            cached=sorted((int(x.name.split("-")[1]) for x in DEST.glob(f"{cursor}-*-{coin}.json")),
                          reverse=True)
            if cached:
                result,name,sha=query(cursor,cached[0],coin)
            else:
                for width in (200,146,96,64):
                    try:
                        result,name,sha=query(cursor,cursor+width-1,coin,attempts=1)
                        break
                    except OSError as err:
                        if "529" not in str(err):raise
                else:
                    result,name,sha=query(cursor,cursor+95,coin)
            hashes[name]=sha
            for block in result:
                head=block["header"]; when=head["timestamp"]
                assert head["number"]==cursor and when>=last_ts
                if cursor==start:assert when==ts
                last_ts=when
                cursor+=1
                if not minute<=when<minute+MIN:continue
                for f in block.get("fills",[]):
                    if not f["crossed"]:continue
                    assert f["coin"]==coin and f["time"]==when
                    data.append((when,float(f["px"]),int(f["tid"])))
                    for sec in OFFSETS:
                        if when>=minute+sec*1000:first.setdefault(sec,when)
            if last_ts>=minute+MIN or (len(first)==len(OFFSETS) and last_ts>max(first.values())):
                break
        else:raise ValueError("Trade coverage did not bracket all deadlines")
        assert len({x[2] for x in data})==len(data)
        assert np.isfinite([x[1] for x in data]).all() and all(x[1]>0 for x in data)
        segment=tuple(np.array([x[i] for x in data],dtype=dtype) for i,dtype in enumerate(("int64","float64","int64")))
        facts=[(minute,coin,sec,*pick(segment,minute,sec),"verified_native_chain_prefix") for sec in OFFSETS]
        record=dict(start=ts,end=last_ts,first_block=start,last_block=cursor-1,hashes=hashes,
                    source=URL,rows=len(data),status="verified")
        print(coin,minute,"verified",len(data),flush=True)
    except (OSError,ValueError,AssertionError,KeyError) as err:
        facts=[]
        record=dict(status="unavailable",reason=repr(err),hashes=hashes,source=URL)
        print(coin,minute,record["reason"],flush=True)
    write_json(DEST.parent/f"prefix-{coin}-{minute}.json",record)
    return facts

def main(additional=False,sensitivity=False):
    DEST.mkdir(parents=True,exist_ok=True)
    path=DEST.parent/"original-request.csv"
    requests=pd.read_csv(path)
    retained=DEST.parent/"original-block-targets.csv"
    for old in (retained,DEST.parent/"original-next-request.csv"):
        if old.exists():
            requests=pd.concat([requests,pd.read_csv(old)],ignore_index=True).drop_duplicates()
    if additional or sensitivity:
        from recover_primary import plan
        new=plan(pd.read_parquet(RUN/"original-account-ledger.parquet"),sensitivity)
        if new.empty:
            print("No remaining admitted primary gaps",flush=True)
            return
        new.to_csv(DEST.parent/"original-next-request.csv",index=False)
        requests=pd.concat([requests,new],ignore_index=True).drop_duplicates()
    requests.to_csv(retained,index=False)
    base=RUN/"original-endpoints.parquet"
    tasks=list(requests[["coin","minute"]].drop_duplicates().itertuples(index=False,name=None))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(one,tasks))
    f=pd.DataFrame([r for records in results for r in records],columns=
                   ["minute","symbol","offset","status","time","low","high","source"])
    out=DEST.parent/"original-block-amendments.parquet"
    f.to_parquet(out,index=False)
    write_json(out.with_suffix(".json"),dict(base=digest(base),sha256=digest(out),resolved=int(f.minute.nunique()),
                                           requests=digest(retained),followup=additional))
if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--additional",action="store_true")
    cli.add_argument("--sensitivity",action="store_true")
    args=cli.parse_args()
    main(args.additional,args.sensitivity)
