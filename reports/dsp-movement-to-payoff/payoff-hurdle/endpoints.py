"""Identify first prints of frozen proposals from immutable native sources."""
import argparse
import json
from pathlib import Path
import sys

import duckdb
import numpy as np
import pandas as pd
import psycopg
import zlib

from experiment import ar,EVID,FOLDS,H,MIN,ROOT,RUN
from target_tools import digest,write_json
from archive_checks import identity,verified_raw,SEALS
sys.path.insert(0,str(ROOT/"reports/dsp-movement-to-payoff/full-pretest/endpoint-recovery"))
from adjudicate_native import reconcile
import strict_dense as st

DAY=1440*MIN
SCHEMA=["coin","event_ms","price","size","trade_id","seq","liquidation"]
RAW=ar.RT/"joint-net-return/raw"
BOOK=None

def raw_day(day,keys,cat,cache_tag="raw-minutes"):
    source=RAW/(day+".parquet")
    if not source.exists():return {},{}
    stamp=cat[day]["lfs"]["oid"]
    receipt=ar.RT/"joint-net-return/marks"/(day+".json")
    assert json.loads(receipt.read_bytes())["raw_sha256"]==stamp
    cache=RUN/cache_tag/(day+".parquet")
    cache.parent.mkdir(exist_ok=True)
    key_hash=digest_keys(keys)
    meta=cache.with_suffix(".json")
    if cache.exists() and meta.exists():
        r=json.loads(meta.read_bytes())
        if r["keys"]==key_hash and r["raw"]==stamp:
            assert digest(cache)==r["sha256"]
            return {k:g for k,g in pd.read_parquet(cache).groupby(["minute","coin"],sort=False)},r
    SEALS.mkdir(exist_ok=True)
    native_stat=identity(source)
    verified_raw(day,stamp)
    with duckdb.connect(config={"threads":2,"memory_limit":"1GB"}) as db:
        db.register("wanted",keys)
        table=db.execute("""
            WITH fills AS (
              SELECT coin,price::double price,size::double size,epoch_ms(timestamp) event_ms,
                trade_id,file_row_number seq,crossed,coalesce(is_liquidation,false) liq
              FROM read_parquet(?,file_row_number=true)
              WHERE dex='hyperliquid' AND asset_class='perp' AND quote_symbol='USDC'
            ), subset AS (
              SELECT f.*, w.minute FROM fills f JOIN wanted w
                ON f.coin=w.coin AND f.event_ms//60000*60000=w.minute
            ), flags AS (
              SELECT minute,coin,trade_id,bool_or(liq) liquidation,
                count(*) sides,count(DISTINCT event_ms) nt,count(DISTINCT price) np,count(DISTINCT size) ns
              FROM subset GROUP BY minute,coin,trade_id
            )
            SELECT s.minute,s.coin,s.event_ms,s.price,s.size,s.trade_id,s.seq,f.liquidation,
              f.sides=2 AND f.nt=1 AND f.np=1 AND f.ns=1 AS paired
            FROM subset s JOIN flags f USING (minute,coin,trade_id)
            WHERE s.crossed ORDER BY s.minute,s.coin,s.event_ms,s.seq
            """,[str(source)]).df()
    assert identity(source)==native_stat
    table.to_parquet(cache,index=False)
    r=dict(keys=key_hash,raw=stamp,source=str(source.relative_to(ROOT)),sha256=digest(cache))
    write_json(meta,r)
    return {k:g for k,g in table.groupby(["minute","coin"],sort=False)},r

def digest_keys(keys):
    import hashlib
    return hashlib.sha256(keys[["minute","coin"]].to_csv(index=False).encode()).hexdigest()

def read_recorder(day,keys):
    if day<"2026-11-18":return {},{}
    cache=RUN/"recorder-minutes"/(day+".parquet")
    cache.parent.mkdir(exist_ok=True)
    seal=cache.with_suffix(".json")
    key_hash=digest_keys(keys)
    if cache.exists() and seal.exists():
        stamp=json.loads(seal.read_bytes())
        if stamp["keys"]==key_hash:
            assert digest(cache)==stamp["sha256"]
            return {k:g for k,g in pd.read_parquet(cache).groupby(["minute","coin"],sort=False)},stamp
    # Original recorder database, historical predicates only.
    passfile=ar.RT/"db/pgpass"
    host,port,name,user,_=next(x.split(":",4) for x in passfile.read_text().splitlines()
                               if x.split(":",4)[2]=="ordered_shadow")
    start=int(keys.minute.min());end=int(keys.minute.max()+MIN)
    rows=[]
    wanted=set(keys[["minute","coin"]].itertuples(index=False,name=None))
    with psycopg.connect(host=host,port=port,dbname=name,user=user,passfile=str(passfile),connect_timeout=8,
                         options="-c default_transaction_read_only=on -c statement_timeout=60000") as db:
        db.execute("set transaction isolation level repeatable read read only")
        for coin in sorted(keys.coin.unique()):
            q="""SELECT event_ms,received_ms,payload FROM public_market.observation
                 WHERE source='hl_trade' AND symbol=%s AND event_ms >= %s AND event_ms < %s
                 ORDER BY event_ms,received_ms,fingerprint"""
            with db.cursor() as cur:
                cur.execute(q,(coin,start,end))
                for i,(tm,received,blob) in enumerate(cur):
                    minute=tm//MIN*MIN
                    if (minute,coin) not in wanted:continue
                    f=json.loads(zlib.decompress(blob))
                    assert f["coin"]==coin and int(f["time"])==tm
                    rows.append((minute,coin,tm,float(f["px"]),float(f["sz"]),int(f["tid"]),i,False,received))
    tape=pd.DataFrame(rows,columns=["minute",*SCHEMA,"received_ms"])
    tape.to_parquet(cache,index=False)
    stamp=dict(keys=key_hash,source="ordered_shadow.public_market.observation/hl_trade",
               sha256=digest(cache),rows=len(rows),retrieved_utc=pd.Timestamp.now(tz="UTC").isoformat())
    write_json(seal,stamp)
    return {k:g for k,g in tape.groupby(["minute","coin"],sort=False)},stamp

def validated(tape,expected,mark=None):
    if tape is None or expected is None:return None
    cols=["trade_id","event_ms","price","size"]
    tape=tape.drop_duplicates(cols)
    if tape.empty or tape.trade_id.duplicated().any():return None
    if not (np.isfinite(tape[["price","size"]]).all().all() and (tape[["price","size"]]>0).all().all()):return None
    if mark is not None:
        if len(tape)!=mark.n or mark.ids!=mark.n or mark.invalid or not tape.paired.all():return None
    if not reconcile(tape,expected):return None
    tape=tape.sort_values(["event_ms","seq"])
    return tape.event_ms.to_numpy("int64"),tape.price.to_numpy("float64"),tape.trade_id.to_numpy("int64")

def prior_overlay():
    f=ROOT/"reports/dsp-movement-to-payoff/full-pretest/endpoint-recovery/evidence/recovered-status.csv"
    m=json.loads(f.with_name("manifest.json").read_bytes())["files"]
    assert digest(f)==m[str(f.relative_to(ROOT))]
    known={}
    for r in pd.read_csv(f).itertuples():
        for leg,minute,seconds in (("entry",r.origin,2),("exit",r.origin+r.horizon*MIN,0)):
            v=tuple(getattr(r,leg+"_"+k) for k in ("status","time","low","high"))
            key=(minute,r.symbol,seconds)
            if key in known:assert known[key]==v
            known[key]=v
    return known,digest(f)

def pick(seg,minute,offset):
    if seg is None:return ("missing",np.nan,np.nan,np.nan)
    if isinstance(seg,str):return ("conflict",np.nan,np.nan,np.nan)
    ts,price,_=seg
    i=np.searchsorted(ts,minute+offset*1000)
    if i==len(ts):return ("empty",np.nan,np.nan,np.nan)
    first=int(ts[i])
    assert minute+offset*1000<=first<minute+MIN
    last=np.searchsorted(ts,first,side="right")
    lo=float(price[i:last].min()); hi=float(price[i:last].max())
    return ("unique" if lo==hi else "tied",first,lo,hi)

def tape_keys(q):
    entries=q[["origin","coin"]].rename(columns={"origin":"minute"})
    close=entries.assign(minute=q.origin+H[q.h]*MIN)
    long=entries[q.long_match].assign(minute=q.loc[q.long_match,"origin"]+30*MIN)
    d=pd.concat([entries,close,long],ignore_index=True).drop_duplicates()
    d["coin"]=np.asarray(ar.COINS)[d.coin.to_numpy(int)]
    d["bucket"]=d.minute//(5*MIN)*(5*MIN)
    d["date"]=pd.to_datetime(d.minute,unit="ms",utc=True).dt.strftime("%Y-%m-%d")
    return d.sort_values(["minute","coin"])

def archived_blocks(day_keys):
    requested={}
    for t,s in day_keys[["minute","coin"]].itertuples(index=False,name=None):
        requested.setdefault(t,set()).add(s)
    verified={}
    proof={}
    dirs=("joint-clock/blocks","joint-clock/blocks/second-pass","joint-clock/short-clock-blocks",
          "joint-clock/portal","warning-issuance/transfer-source/portal","movement-trade-clock/portal-minutes")
    for folder in dirs:
        path=ar.RT/folder
        for start in sorted(set(requested)|{x//(5*MIN)*(5*MIN) for x in requested}):
            for file in (path/f"{start}.json",path/f"{start}-{start+MIN}.json",path/f"{start}-{start+5*MIN}.json"):
                raw=file.with_suffix(".parquet")
                if not raw.exists() or not file.exists():continue
                r=json.loads(file.read_bytes())
                if r.get("status")!="fetched":continue
                end=r.get("end",start+(MIN if "minute" in r else 5*MIN))
                if not (r["first_timestamp"]<start and r["last_timestamp"]>=end):
                    continue
                q=[(t,c) for t in range(start,end,MIN) for c in requested.get(t,set()) if c in r["symbols"]]
                if not q:continue
                assert digest(raw)==r["sha256"]
                proof[str(raw.relative_to(ROOT))]=r["sha256"]
                t=pd.read_parquet(raw)
                assert t.coin.isin(r["symbols"]).all() and t.event_ms.between(start,end-1).all()
                assert np.isfinite(t[["price","size"]].to_numpy(dtype=float)).all()
                assert (t[["price","size"]]>0).all().all() and not t.trade_id.duplicated().any()
                t=t.sort_values(["event_ms","seq"])
                for minute,s in q:
                    g=t[(t.coin==s)&t.event_ms.between(minute,minute+MIN-1)]
                    seg=g.event_ms.to_numpy("int64"),g.price.to_numpy("float64"),g.trade_id.to_numpy("int64")
                    key=(minute,s)
                    old=verified.get(key)
                    if old is not None and (isinstance(old,str) or sorted(zip(*old))!=sorted(zip(*seg))):
                        verified[key]="conflict"
                    else:
                        verified[key]=seg
    return verified,proof

def extract(job):
    day,wanted,archive,catalog,old=job
    keys=wanted[["minute","coin"]].reset_index(drop=True)
    raw,meta=raw_day(day,keys,catalog)
    try:
        rec,rec_meta=read_recorder(day,keys)
    except psycopg.Error as error:
        rec,rec_meta={},dict(unavailable=type(error).__name__)
    mark={}
    p=ar.RT/"joint-net-return/marks"/(day+".parquet")
    if raw:
        raw_meta=json.loads(p.with_suffix(".json").read_bytes())
        assert digest(p)==raw_meta["marks_sha256"]
        mark={(r.minute,r.coin):r for r in pd.read_parquet(p).itertuples() if (r.minute,r.coin) in raw}
    blocks,block_proof=archived_blocks(keys) if not raw else ({},{})
    rows=[]
    for t,s in keys.itertuples(index=False,name=None):
        bar=BOOK.ohlcv(s,t)
        k=(t,s)
        a=validated(raw.get(k),bar,mark.get(k)) if k in mark else None
        b=validated(rec.get(k),bar)
        if a is not None and b is not None:
            # Raw and recorder order within a millisecond may differ.
            assert sorted(zip(*a))==sorted(zip(*b))
        c=a if a is not None else b
        source="reservoir_native" if a is not None else "recorder_native" if b is not None else "prior_archive"
        if c is None and (t,s) in blocks:
            c=blocks[t,s]
            source="verified_block_archive"
        if c is None:
            c=archive(s,t)
        for offset in (0,2,10):
            v=pick(c,t,offset)
            provenance=source if v[0] in ("unique","tied","empty") else v[0]
            prev=old.get((t,s,offset))
            if prev is not None:
                if v[0] in ("unique","tied"):
                    assert np.allclose(v[1:],prev[1:],rtol=0,atol=1e-10),(k,offset,v,prev)
                v=prev
                provenance="published_recovery"
            rows.append((t,s,offset,*v,provenance))
    return day,rows,dict(raw=meta,recorder=rec_meta,blocks=block_proof)

def main(fold):
    global BOOK
    proposals=RUN/(fold+"-proposals.parquet")
    p=json.loads(proposals.with_suffix(".json").read_text())
    assert digest(proposals)==p["outputs"][proposals.name]
    q=pd.read_parquet(proposals)
    keys=tape_keys(q)
    if keys.empty:
        raise ValueError(f"No usable endpoint requests for {fold}")
    BOOK=st.paired.prepare(int(keys.minute.min()-60*MIN),int(keys.minute.max()+MIN))
    day_keys=dict(tuple(keys[["date","bucket","coin"]].drop_duplicates().rename(columns={"coin":"symbol"}).groupby("date",sort=True)))
    cat=st.print_extract.read_catalog()
    old,old_hash=prior_overlay()
    rows=[];receipts={}
    columns=["minute","symbol","offset","status","time","low","high","source"]
    for i,(date,g) in enumerate(keys.groupby("date",sort=True)):
        local=RUN/"endpoint-days"/f"{fold}-{date}.parquet"
        local.parent.mkdir(exist_ok=True)
        proof=local.with_suffix(".json")
        stamp=dict(keys=digest_keys(g),code=digest(Path(__file__)),old=old_hash)
        if proof.exists() and local.exists():
            part=json.loads(proof.read_bytes())
            if part["stamp"]==stamp:
                assert digest(local)==part["sha256"]
                rows.extend(pd.read_parquet(local).itertuples(index=False,name=None))
                receipts[date]=part["sources"]
                continue
        if (RAW/(date+".parquet")).exists():
            legacy={}
            for directory,pattern in (("unfrozen-brackets/recovered",date+"*.parquet"),
                                      ("net-return/minutes",date+".parquet")):
                for file in (ar.RT/directory).glob(pattern):
                    legacy[str(file.relative_to(ROOT))]=digest(file)
            found={}
            want=set(zip(g.minute,g.coin))
            for path in legacy:
                for r in pd.read_parquet(ROOT/path).itertuples():
                    k=(r.minute,r.symbol)
                    if k not in want:continue
                    a=(r.t,r.p,r.ids)
                    if k in found and (isinstance(found[k],str) or not st.prints.agree(a,found[k])):
                        found[k]="conflict"
                    else:
                        found[k]=a
            fallback=lambda coin,t:found.get((t,coin))
        else:
            archive=st.prints.Archive({date:day_keys[date]},BOOK)
            fallback=archive.segment
            legacy=archive.digests
        name,new,receipt=extract((date,g,fallback,cat,old))
        rows.extend(new)
        receipts[name]=receipt | dict(legacy=legacy)
        pd.DataFrame(new,columns=columns).to_parquet(local,index=False)
        write_json(proof,dict(stamp=stamp,sha256=digest(local),sources=receipts[name]))
        if i%15==0:print(fold,i+1,date,len(rows),flush=True)
    out=RUN/(fold+"-endpoints.parquet")
    pd.DataFrame(rows,columns=["minute","symbol","offset","status","time","low","high","source"]).to_parquet(out,index=False)
    write_json(out.with_suffix(".json"),dict(proposals=digest(proposals),published=old_hash,sources=receipts,
                                              output=digest(out)))
    print("Validated endpoints",fold,len(rows),flush=True)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("fold",choices=FOLDS)
    main(cli.parse_args().fold)
