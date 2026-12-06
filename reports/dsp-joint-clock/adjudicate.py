"""Reconcile exact first prints with archived native evidence before grading any model."""
import argparse
import json
from collections import defaultdict
import numpy as np
import pandas as pd

from plan import CLOCK, HERE, KEY, MIN, OUT, PERIOD
from exact_replay import CANDLES, ACCEPTED, match_ohlcv, native_values, official_values, validate
from trade_input import sha


def receipt(path):
    return json.loads(path.read_text())


def verified_file(path, digest):
    assert sha(path)==digest,path
    return pd.read_parquet(path)


def aggregates(w):
    path = OUT.parent/"november-gap/boundary/dataset/bars.parquet"
    expected = json.loads((HERE.parent/"dsp-movement-joint/evidence/input-hashes.json").read_text())
    root = HERE.parents[1]
    assert sha(path)==expected[str(path.relative_to(root))]
    frozen = pd.read_parquet(path,columns=["timestamp","instrument_id",*CANDLES,"trade_count"])
    frozen["symbol"] = frozen.instrument_id.str.rsplit(":",n=1).str[-1]
    frozen.rename(columns={"timestamp":"origin"},inplace=True)
    part = w[["origin","symbol"]].merge(frozen,on=["origin","symbol"],validate="one_to_one")
    return {(r.origin,r.symbol):np.array([getattr(r,k) for k in [*CANDLES,"trade_count"]])
            for r in part.itertuples()}


def load_day(day, windows):
    sources = defaultdict(list)
    def add(df,kind,digest,allowed,complete=False,offset=None):
        grouped = {k:g for k,g in df.groupby(["origin","coin"],sort=False)}
        for k in allowed:
            if k in grouped or complete:
                sources[k].append((kind,digest,grouped.get(k,df.iloc[:0]),complete,offset))
    for root,kind in ((OUT,"reservoir"),(OUT,"ironflow"),(CLOCK,"reservoir_cached"),(CLOCK,"ironflow_cached")):
        folder=root/("ironflow" if kind.startswith("ironflow") else "trade-days")
        path=folder/f"{day}.json"
        if not path.exists():
            continue
        r=receipt(path)
        if r["status"]=="fetched":
            df=verified_file(path.with_suffix(".parquet"),r["selected_sha256"])
            keys=set(zip(df.origin,df.coin))
            add(df,kind,r["selected_sha256"],keys)
    for root in (OUT,CLOCK):
        for origin,part in windows.groupby("origin"):
            path=root/"portal"/f"{origin}.json"
            if not path.is_file():
                continue
            r=receipt(path)
            if r["status"]!="fetched":
                continue
            assert r["first_timestamp"]<origin and r["last_timestamp"]>=origin+PERIOD
            df=verified_file(path.with_suffix(".parquet"),r["sha256"])
            allow={(origin,s) for s in r["symbols"] if s in set(part.symbol)}
            add(df.assign(origin=origin),"sqd" if root==OUT else "sqd_cached",r["sha256"],allow,True)
        folder=root/"portal-minutes"
        if folder.is_dir():
            for r in windows[windows.first_hit_mask.isin([1,2,4,8,16])].itertuples():
                offset=int(r.first_hit_mask).bit_length()-1
                path=folder/f"{r.origin+offset*MIN}.json"
                if not path.is_file():
                    continue
                rec=receipt(path)
                if rec["status"]=="fetched" and r.symbol in rec["symbols"]:
                    df=verified_file(path.with_suffix(".parquet"),rec["sha256"])
                    add(df.assign(origin=r.origin),"sqd_minute",rec["sha256"],[(r.origin,r.symbol)],False,offset)
    recorder=OUT/"recorder/receipts.json"
    if recorder.is_file():
        for r in receipt(recorder)["days"]:
            if r["date"]==day:
                df=verified_file(recorder.parent/f"{day}.parquet",r["sha256"])
                add(df,"recorder",r["sha256"],set(zip(df.origin,df.coin)))
    tar=OUT/"tardis/receipts.json"
    if day=="2026-12-01" and tar.is_file():
        for r in receipt(tar):
            if r["status"]=="fetched":
                df=verified_file(tar.parent/f'{r["symbol"]}.parquet',r["selected_sha256"])
                add(df,"tardis",r["selected_sha256"],set(zip(df.origin,df.coin)))
    return sources


def signature(t):
    s=t.sort_values("trade_id")
    return s[["event_ms","trade_id"]].to_numpy(dtype="int64"),s[["price","size"]].to_numpy(dtype="float64")


def assessment(r, source, minutes, official, frozen):
    kind,digest,t,complete,offset=source
    if t.empty and complete:
        any_volume=(np.nansum(minutes[:,4])>0 or (official is not None and official[4]>0)
                    or (frozen is not None and frozen[4]>0))
        if not any_volume and (int(r.first_hit_mask)&32):
            return "contiguous_blocks_no_trades",dict(exact_ms=-1,mask=32,side="unknown",first_trade_id="")
        return "empty_conflicts_with_native_evidence",{}
    method,res=validate(r,t,minutes,official,only_minute=offset)
    if method in ACCEPTED:
        return method,res
    if method!="insufficient_native_completeness":
        return method,res
    flag=res["mask"]
    if not (int(r.first_hit_mask)&flag):
        return "conflicts_with_frozen_path",res
    if complete:
        method="bracketed_contiguous_hypercore_blocks"
    elif frozen is not None and np.isfinite(frozen).all() and len(t)==frozen[5] and match_ohlcv(
            t.sort_values(["event_ms","seq"]),frozen[:5]):
        method="frozen_native_5m_ohlcv_and_count"
    # This branch needs its own tie-aware side derivation as validate returned before it.
    exact=res["exact_ms"]
    marks=10000*np.log(t.loc[t.event_ms==exact,"price"].to_numpy()/r.anchor_price)
    up,down=(marks>=r.band_bp).any(),(marks<=-r.band_bp).any()
    res["side"]=("up" if up else "down") if up!=down else "unknown"
    return method,res


GOOD = ACCEPTED | {"contiguous_blocks_no_trades","bracketed_contiguous_hypercore_blocks",
                   "frozen_native_5m_ohlcv_and_count","two_full_native_tapes"}


def adjudicate(r,sources,minutes,official,frozen):
    checks=[]
    for src in sources:
        name,digest,*_=src
        method,data=assessment(r,src,minutes,official,frozen)
        checks.append((src,method,data))
    for i,(src,method,data) in enumerate(checks):
        if method!="insufficient_native_completeness" or src[-1] is not None:
            continue
        for other,m,d in checks:
            if other[0].split("_")[0]==src[0].split("_")[0] or other[-1] is not None:
                continue
            if len(src[2])!=len(other[2]) or m not in GOOD|{"insufficient_native_completeness"}:
                continue
            times,values=signature(src[2])
            ot,ov=signature(other[2])
            if np.array_equal(times,ot) and np.allclose(values,ov,rtol=0,atol=1e-10):
                checks[i]=(src,"two_full_native_tapes",data)
                break
    valid=[(s,m,d) for s,m,d in checks if m in GOOD]
    conflicts=False
    if valid:
        events={d["exact_ms"] for s,m,d in valid}
        sides={d["side"] for s,m,d in valid if d["side"] in ("up","down")}
        conflicts=len(events)>1 or len(sides)>1 or (r.side in ("up","down") and sides and r.side not in sides)
        # Multiple trades within a native millisecond can be reported in a different order.
        # Require identical crossing-ID sets at that instant before accepting this case.
        ids={str(d.get("first_trade_id","")) for s,m,d in valid}
        if len(ids)>1:
            sets=[]
            for src,_,d in valid:
                ts=src[2]
                at=ts[ts.event_ms.eq(d["exact_ms"])]
                crosses=abs(10000*np.log(at.price.to_numpy()/r.anchor_price))>=r.band_bp
                sets.append(frozenset(at.loc[crosses,"trade_id"].astype(str)))
            conflicts=conflicts or len(set(sets))!=1
    if valid and not conflicts:
        src,m,d=valid[0]
        if any(c[2]["side"]=="unknown" for c in valid):
            d=dict(d,side="unknown")
        elif sides:
            d=dict(d,side=next(iter(sides)))
        if len(ids)>1:
            d=dict(d,first_trade_id="|".join(sorted(sets[0])))
    elif checks:
        src,m,d=checks[0]
        if conflicts:
            m="conflicting_validated_native_trades"
    else:
        src,m,d=("", "", None,False,None),"no_usable_source",{}
    return dict(origin=r.origin,asset=r.asset,symbol=r.symbol,date=r.date,old_status=r.status,
                method=m,accepted=bool(valid) and not conflicts,source=src[0],source_digest=src[1],
                checks="|".join(s[0]+":"+reason for s,reason,_ in checks),**d)


def main(partition):
    w=pd.read_parquet(OUT/"windows.parquet")
    if partition=="early":
        w=w[w.date.le("2026-11-17")]
    elif partition=="late":
        w=w[w.date.gt("2026-11-17")]
    official=official_values()
    agg=aggregates(w)
    native=native_values(w)
    rows=[]
    for day,part in w.groupby("date"):
        sources=load_day(day,part)
        for r in part.itertuples():
            key=(r.origin,r.symbol)
            rows.append(adjudicate(r,sources.get(key,[]),native[r.origin,r.asset],official.get(key),agg.get(key)))
    ledger=pd.DataFrame(rows)
    ledger.to_parquet(OUT/f"amendments-{partition}.parquet",index=False)
    print(ledger.groupby(["accepted","method"]).size(),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("partition",choices=["early","late"])
    main(parser.parse_args().partition)
