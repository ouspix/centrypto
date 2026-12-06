"""Refine unresolved races with bracketed native blocks; reuse verified time anchors."""
import argparse
import json
import subprocess
from email.utils import parsedate_to_datetime
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from pathlib import Path
import numpy as np
import pandas as pd

from plan import CLOCK, KEY, MIN, OUT, PERIOD
from adjudicate import GOOD, adjudicate, aggregates, native_values, official_values, receipt, verified_file
from trade_input import sha
from portal import PORTAL, COLUMNS

DEST=OUT/"blocks"
FIELDS=dict(block={"number":True,"timestamp":True},fill={k:True for k in ("time","tid","coin","px","sz","crossed")})
LOCK=Lock()


class PortalBusy(OSError):
    def __init__(self,status,delay):
        super().__init__("SQD HTTP "+status)
        self.status=status
        self.delay=delay


def request(url,body=None):
    cmd=["curl","-sS","--max-time","18","-w","\n%{http_code}",url]
    if body is not None:
        cmd+=["-H","Content-Type: application/json","--data-binary","@-"]
    with tempfile.NamedTemporaryFile() as headers:
        cmd+=["-D",headers.name]
        res=subprocess.run(cmd,input=json.dumps(body).encode() if body else None,capture_output=True)
        data,_,code=res.stdout.rpartition(b"\n")
        if code in (b"429",b"529"):
            retry=60 if code==b"429" else 3
            for line in Path(headers.name).read_text(errors="replace").splitlines():
                if line.lower().startswith("retry-after:"):
                    value=line.partition(":")[2].strip()
                    try:
                        retry=max(retry,int(value) if value.isdigit() else parsedate_to_datetime(value).timestamp()-time.time())
                    except (ValueError,TypeError):
                        pass
            raise PortalBusy(code.decode(),retry)
        if res.returncode or code!=b"200":
            raise OSError("SQD HTTP "+code.decode(errors="replace"))
    return [json.loads(v) for v in data.splitlines() if v] if body else json.loads(data)


def anchors():
    pairs=[]
    for base in (CLOCK,OUT):
        for folder in ("portal","portal-minutes","blocks"):
            for path in (base/folder).glob("*.json"):
                r=receipt(path)
                if r.get("status")=="fetched" and "first_block" in r:
                    pairs.extend([(r["first_timestamp"],r["first_block"]),(r["last_timestamp"],r["last_block"])])
    return sorted(set(pairs))


def estimate(start,known):
    tm=np.array([p[0] for p in known],np.int64)
    num=np.array([p[1] for p in known],np.int64)
    i=np.searchsorted(tm,start)
    if 0<i<len(tm) and tm[i]-tm[i-1]<6*3600000:
        return int(np.interp(start,tm[i-1:i+1],num[i-1:i+1]))
    # Only use short extrapolation from actual nearby recorded headers.
    j=np.abs(tm-start).argmin() if len(tm) else -1
    if j>=0 and abs(tm[j]-start)<3600000:
        return int(num[j]+(start-tm[j])/75)
    return int(request(f"{PORTAL}/timestamps/{(start-3000)//1000}/block")["block_number"])


def download(start,end,symbols,known):
    guess=estimate(start-14000,known)
    for attempt in range(4):
        rows=[]; ranges=[]; first_t=last_t=last_block=None
        cursor=guess
        for part in range(14):
            stop=cursor+min(2100,max(128,int((end-(start-20000 if last_t is None else last_t))/65)+180))
            payload=dict(type="hyperliquidFills",fromBlock=cursor,toBlock=stop,includeAllBlocks=True,
                         fields=FIELDS,fills=[{"coin":symbols}])
            data=request(f"{PORTAL}/stream",payload)
            if not data:
                raise ValueError("empty response")
            ranges.append([cursor,stop])
            for block in data:
                n=int(block["header"]["number"]); ts=int(block["header"]["timestamp"])
                if last_block is None:
                    assert n==guess
                    first_t=ts
                else:
                    assert n==last_block+1 and ts>=last_t
                last_block,last_t=n,ts
                if start<=ts<end:
                    for m,fill in enumerate(block.get("fills",())):
                        if fill.get("crossed") and fill["coin"] in symbols:
                            assert ts==int(fill["time"])
                            rows.append((fill["coin"],ts,float(fill["px"]),float(fill["sz"]),int(fill["tid"]),n*100000+m))
            assert cursor<=last_block<=stop
            if first_t>=start or last_t>=end:
                break
            cursor=last_block+1
        if first_t<start and last_t>=end:
            return rows,dict(first_timestamp=first_t,last_timestamp=last_t,first_block=guess,last_block=last_block,queries=ranges)
        # Recenter against the newly observed chain clock. Results must ultimately bracket in full.
        spacing=max(15,(last_t-first_t)/max(1,last_block-guess))
        guess=int(guess+(start-first_t-10000)/spacing)
    raise ValueError("unbracketed native headers")


def build_plan():
    from joint_replay import adjudicated
    clocks=pd.read_parquet(OUT/"clock-ledger.parquet")
    links=pd.read_parquet(OUT/"targets.parquet")
    u=clocks[clocks.targeted & clocks.winner.lt(0)]
    a=adjudicated("expanded")
    work=links[links.warning.isin(u.origin)].merge(a.loc[~a.accepted,KEY],on=KEY).drop_duplicates(KEY)
    w=work[KEY].merge(pd.read_parquet(OUT/"windows.parquet"),on=KEY,validate="one_to_one")
    # Known first-hit minute permits a shorter complete query. Other candidates need the whole window.
    offset=w.first_hit_mask.map({1:0,2:1,4:2,8:3,16:4}).fillna(-1).astype(int)
    w["begin"]=w.origin+offset.clip(lower=0)*MIN
    w["end"]=np.where(offset<0,w.origin+PERIOD,w.begin+MIN)
    w.to_parquet(DEST/"requests.parquet",index=False)
    return w


def fetch():
    DEST.mkdir(exist_ok=True)
    path=DEST/"requests.parquet"
    w=pd.read_parquet(path) if path.is_file() else build_plan()
    known=anchors()
    next_allowed=[0.0]
    def task(pair):
        (start,end),g=pair
        start=int(start);end=int(end)
        symbols=sorted(g.symbol.unique())
        file=DEST/f"{start}-{end}.parquet"
        flags=file.with_suffix(".json")
        if flags.is_file() and receipt(flags)["status"]=="fetched":
            assert sha(file)==receipt(flags)["sha256"]
            return "cached"
        r=dict(start=start,end=end,symbols=symbols,source=f"{PORTAL}/stream")
        with LOCK:
            snapshot=list(known)
        try:
            with LOCK:
                delay=max(0.0,next_allowed[0]-time.monotonic())
            if delay>0:
                time.sleep(delay)
            rows,headers=download(start,end,symbols,snapshot)
            df=pd.DataFrame(rows,columns=COLUMNS).assign(dex="hyperliquid",asset_class="perp",quote_symbol="USDC")
            df.to_parquet(file,index=False,compression="zstd")
            r.update(**headers,rows=len(df),sha256=sha(file),status="fetched")
            with LOCK:
                known.extend([(headers["first_timestamp"],headers["first_block"]),(headers["last_timestamp"],headers["last_block"])])
                known.sort()
        except PortalBusy as err:
            with LOCK:
                next_allowed[0]=max(next_allowed[0],time.monotonic()+err.delay)
            r.update(status="unavailable",error=str(err),retry_after_seconds=err.delay)
        except (ValueError,OSError,AssertionError,KeyError) as err:
            r.update(status="unavailable",error=repr(err))
        r["retrieved_utc"]=pd.Timestamp.now(tz="UTC").isoformat()
        flags.write_text(json.dumps(r,indent=2)+"\n")
        return r["status"]
    jobs=list(w.groupby(["begin","end"]))
    print(len(jobs),"distinct remaining exact-time requests",flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        for i,status in enumerate(pool.map(task,jobs),1):
            print(i,status,flush=True)


def retry():
    # A serial second pass only for still unidentified races with no proved simultaneous first prints.
    # Honor the public service cooldown, stop on repeated rate limits, and preserve the original receipts.
    w=pd.read_parquet(DEST/"requests.parquet")
    ts=pd.read_parquet(OUT/"timestamps.parquet")
    u=ts[ts.targeted & ts.winner.lt(0) & ts.first_ms.isna()]
    links=pd.read_parquet(OUT/"targets.parquet")
    wanted=links[links.warning.isin(u.origin)][KEY].drop_duplicates()
    g=w.merge(wanted,on=KEY,validate="one_to_one")
    known=anchors()
    retry_dir=DEST/"second-pass"
    retry_dir.mkdir(exist_ok=True)
    rows=[]
    limits=0
    for (begin,end),part in g.groupby(["begin","end"]):
        begin=int(begin);end=int(end)
        file=DEST/f"{begin}-{end}.parquet"
        flags=file.with_suffix(".json")
        old=receipt(flags)
        if old["status"]=="fetched":
            continue
        symbols=sorted(part.symbol.unique())
        item=dict(start=begin,end=end,symbols=symbols,source=f"{PORTAL}/stream")
        try:
            prints,headers=download(begin,end,symbols,known)
            df=pd.DataFrame(prints,columns=COLUMNS).assign(dex="hyperliquid",asset_class="perp",quote_symbol="USDC")
            sub=retry_dir/file.name
            df.to_parquet(sub,index=False,compression="zstd")
            item.update(**headers,rows=len(df),sha256=sha(sub),status="fetched")
            known=sorted(known+[(headers["first_timestamp"],headers["first_block"]),(headers["last_timestamp"],headers["last_block"])])
            limits=0
        except PortalBusy as err:
            item.update(status="unavailable",error=str(err),retry_after_seconds=err.delay)
            limits=limits+1 if err.status=="429" else 0
            if limits<3 and err.delay<=180:
                time.sleep(err.delay)
        except (ValueError,OSError,AssertionError,KeyError) as err:
            item.update(status="unavailable",error=repr(err))
        item["retrieved_utc"]=pd.Timestamp.now(tz="UTC").isoformat()
        (retry_dir/flags.name).write_text(json.dumps(item,indent=2)+"\n")
        rows.append(item)
        print(len(rows),item["status"],item.get("error",""),flush=True)
        if limits>=3 or item.get("retry_after_seconds",0)>180:
            break
        time.sleep(0.5)


def validate_blocks(output=None):
    w=pd.read_parquet(DEST/"requests.parquet")
    output=output or OUT/"block-refinements.parquet"
    if w.empty:
        pd.DataFrame().to_parquet(output,index=False)
        return
    mins=native_values(w); official=official_values(); agg=aggregates(w)
    result=[]
    for (begin,end),part in w.groupby(["begin","end"]):
        file=DEST/f"{begin}-{end}.json"
        if not file.exists():
            continue
        r=receipt(file)
        alternative=DEST/"second-pass"/file.name
        if r["status"]!="fetched" and alternative.is_file() and receipt(alternative)["status"]=="fetched":
            file=alternative
            r=receipt(file)
        if r["status"]!="fetched":
            continue
        assert r["first_timestamp"]<begin and r["last_timestamp"]>=end
        df=verified_file(file.with_suffix(".parquet"),r["sha256"])
        for row in part[part.symbol.isin(r["symbols"])].itertuples():
            key=(row.origin,row.symbol)
            t=df[df.coin.eq(row.symbol)]
            complete=end-begin==PERIOD
            offset=None if complete else (begin-row.origin)//MIN
            src=("sqd_refinement",r["sha256"],t,complete,offset)
            rec=adjudicate(row,[src],mins[row.origin,row.asset],official.get(key),agg.get(key))
            if rec["accepted"]:
                result.append(rec)
    df=pd.DataFrame(result)
    df.to_parquet(output,index=False)
    print(len(df),"additional windows confirmed",flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("step",choices=["fetch","validate","retry"])
    {"fetch":fetch,"validate":validate_blocks,"retry":retry}[p.parse_args().step]()
