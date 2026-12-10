"""Two-sided breakout watch, using reconciled trade times and subsequent fill proxies."""
import argparse
from functools import lru_cache
import json
from pathlib import Path
import time
import sys
import numpy as np
import pandas as pd

from bracket_path import prepare, price_ticket
from print_extract import HERE, ROOT, RT, ARCH, OUT, CACHE, MIN, DAY, CUTOFF, digest, requested_days, extract
sys.path.insert(0,str(HERE.parent/"dsp-net-return"))
from sources import tapes, validated, official_values, aggregates

EMPTY = (np.empty(0,dtype=np.int64),np.empty(0,dtype=float),np.empty(0,dtype=np.int64))
CONFLICT = "conflict"

def ohlcv_match(actual, expected):
    return (np.allclose(actual[:4],expected[:4],atol=1e-10,rtol=0) and
            np.isclose(actual[4],expected[4],atol=1e-8,rtol=1e-8))

def agree(a,b):
    return all(np.array_equal(x,y) for x,y in zip(a,b))

@lru_cache(maxsize=1)
def portal_minute_files():
    directory=RT/"movement-trade-clock/portal-minutes"
    return {int(p.stem):p for p in directory.glob("*.parquet")}

class Archive:
    def __init__(self,days,book,wait_for_extract=False,source_order=False):
        self.source_order=source_order
        self.wait_for_extract=wait_for_extract
        self.days=days
        self.book=book
        self.digests={}
        keys=pd.concat(days.values(),ignore_index=True)[["bucket","symbol"]].rename(columns={"bucket":"origin"})
        self.aggregate=aggregates(keys)
        self.aggregate.update(official_values())

    @lru_cache(maxsize=3)
    def read(self, day):
        date=pd.Timestamp(day*DAY,unit="ms",tz="UTC").strftime("%Y-%m-%d")
        if date not in self.days:
            return {}
        wanted=self.days[date][["bucket","symbol"]].rename(columns={"bucket":"origin"})
        source={}
        def add(key,seg):
            if key not in source:
                source[key]=seg
            elif isinstance(source[key],str) or not agree(source[key],seg):
                source[key]=CONFLICT
        cache=CACHE/(date+".parquet")
        raw=ARCH/"raw"/(date+".parquet")
        if raw.exists():
            if self.wait_for_extract:
                for _ in range(300):
                    if cache.with_suffix(".json").exists(): break
                    time.sleep(1)
            if not cache.exists():
                raise RuntimeError(f"Run print_extract.py before replay: {date}")
            meta=json.loads(cache.with_suffix(".json").read_text())
            marks=ARCH/"marks"/(date+".parquet")
            assert digest(marks)==meta["marks_sha256"] and digest(cache)==meta["cache_sha256"]
            self.digests[str(cache.relative_to(ROOT))]=meta["cache_sha256"]
            self.digests[str(raw.relative_to(ROOT))]=meta["raw_sha256"]
            self.digests[str(marks.relative_to(ROOT))]=meta["marks_sha256"]
            # The raw/marks pair shares a verified parent. Compare that pair to independent native candles.
            raw_rows={(r.minute,r.symbol):(r.t,r.p,r.ids) for r in pd.read_parquet(cache).itertuples()}
            m=pd.read_parquet(marks,columns=["minute","coin","o","h","l","c","v","n","ids","invalid"])
            bykey={(r.minute,r.coin):r for r in m.itertuples()}
            for bucket,coin in wanted.itertuples(index=False,name=None):
                keys=[(bucket+i*MIN,coin) for i in range(5)]
                records=[bykey[k] for k in keys if k in bykey]
                native5=self.aggregate.get((bucket,coin))
                whole=False
                if native5 is not None and records and all(r.n==r.ids and r.invalid==0 for r in records):
                    implied=(records[0].o,max(r.h for r in records),min(r.l for r in records),
                             records[-1].c,sum(r.v for r in records))
                    whole=ohlcv_match(implied,native5) and sum(r.n for r in records)==native5[5]
                for k in keys:
                    r=bykey.get(k)
                    seg=raw_rows.get(k,EMPTY)
                    independent=self.book.ohlcv(coin,k[0])
                    if r is None:
                        if whole and (independent is None or independent[4]==0):
                            add(k,EMPTY)
                        continue
                    if r.n!=r.ids or r.invalid or len(seg[0])!=r.n:
                        continue
                    if independent is not None:
                        approved=ohlcv_match((r.o,r.h,r.l,r.c,r.v),independent)
                    else:
                        approved=whole
                    if approved:
                        add(k,seg)
        # Minute supplements already compared with native OHLCV or independent aggregate OHLCV+count.
        for path in [*sorted((RT/"unfrozen-brackets/recovered").glob(date+"*.parquet")),
                     *sorted((RT/"net-return/minutes").glob(date+".parquet"))]:
            self.digests[str(path.relative_to(ROOT))]=digest(path)
            for r in pd.read_parquet(path).itertuples():
                add((r.minute,r.symbol),(r.t,r.p,r.ids))
        if not raw.exists():
            legacy=tapes(date,wanted)
            for (bucket,coin),variants in legacy.items():
                for offset in range(5):
                    minute=bucket+offset*MIN
                    candle=self.book.ohlcv(coin,minute)
                    agg=self.aggregate.get((bucket,coin))
                    for src,sha,tape in variants:
                        self.digests[f"legacy:{date}:{src}:{sha}"]=sha
                        v,proof=validated(tape,coin,bucket,minute,candle,agg)
                        if proof:
                            add((minute,coin),(v.event_ms.to_numpy("int64"),v.price.to_numpy("float64"),
                                               v.trade_id.to_numpy("int64")))
        return source

    @lru_cache(maxsize=256)
    def portal_minute(self,minute):
        path=portal_minute_files().get(minute)
        if path is None:
            return {}
        rec=json.loads(path.with_suffix(".json").read_text())
        if rec["status"]!="fetched": return {}
        assert rec["first_timestamp"]<minute and rec["last_timestamp"]>=minute+MIN
        assert digest(path)==rec["sha256"]
        self.digests[str(path.relative_to(ROOT))]=rec["sha256"]
        raw=pd.read_parquet(path)
        result={}
        for coin,df in raw.groupby("coin"):
            assert coin in rec["symbols"]
            candle=self.book.ohlcv(coin,minute)
            if candle is None: continue
            ticks,proof=validated(df,coin,minute//(5*MIN)*(5*MIN),minute,candle,None)
            if proof:
                result[coin]=(ticks.event_ms.to_numpy("int64"),ticks.price.to_numpy("float64"),ticks.trade_id.to_numpy("int64"))
        return result

    def segment(self, symbol, minute):
        prior=self.read(minute//DAY).get((minute,symbol))
        if minute not in portal_minute_files(): return prior
        other=self.portal_minute(minute).get(symbol)
        if other is None or isinstance(prior,str): return prior
        if prior is None or agree(prior,other): return other
        return CONFLICT

def scan(archive,symbol,start,end,low=None,high=None,after_index=None):
    """Search [start,end). A missing or ambiguous earlier event stops attribution."""
    if start>=CUTOFF:
        return "immature",None
    fill=low is None
    limit=min(end,CUTOFF)
    for minute in range(start//MIN*MIN,limit,MIN):
        seg=archive.segment(symbol,minute)
        if isinstance(seg,str):
            return "conflict",None
        if seg is None:
            bar=archive.book.ohlcv(symbol,minute)
            # A complete bar inside both levels rules out touching even on part of this minute.
            if not fill and bar is not None and bar[4]>0 and bar[2]>low and bar[1]<high:
                continue
            return "unknown",None
        t,p,ids=seg
        i=int(np.searchsorted(t,start));j=int(np.searchsorted(t,limit))
        if minute==start//MIN*MIN and after_index is not None:
            i=max(i,after_index+1)
        if i>=j:
            continue
        if fill:
            tied=p[i:min(j,int(np.searchsorted(t,t[i],side="right")))]
            if np.any(tied!=p[i]) and not getattr(archive,"source_order",False):
                return "ambiguous",None
            return "event",(int(t[i]),float(p[i]),int(ids[i]),i,0)
        hits=np.flatnonzero((p[i:j]<=low)|(p[i:j]>=high))
        if not len(hits):
            continue
        a=i+int(hits[0]);last=min(j,int(np.searchsorted(t,t[a],side="right")))
        simultaneous=p[a:last]
        if (simultaneous<=low).any() and (simultaneous>=high).any():
            return "ambiguous",None
        return "event",(int(t[a]),float(p[a]),int(ids[a]),a,1 if p[a]>=high else -1)
    return ("immature" if end>CUTOFF else "none"),None

def fixed_exit(archive,symbol,entry,price,side):
    due=entry+5*MIN+2000
    state,fill=scan(archive,symbol,due,due+MIN+1)
    if state!="event":
        return dict(deadline5_status=state+"_exit")
    tm,px,trade_id,_,_=fill
    factor,_=archive.book.funding_factor(symbol,entry,tm)
    if not np.isfinite(factor):
        return dict(deadline5_status="unknown_funding",deadline5_ms=tm,deadline5_px=px)
    payoff=price_ticket(price,px,side,factor)
    return dict(deadline5_status="priced",deadline5_ms=tm,deadline5_px=px,deadline5_id=str(trade_id),
                deadline5_net=payoff["net"],deadline5_net_stress=payoff["net_stress"])

def one(archive,origin,symbol,ref):
    row=dict(status="reference_unknown",side=0,deadline5_status="entry_unavailable",deadline5_net=np.nan,deadline5_net_stress=np.nan,trigger_ms=None,trigger_px=None,entry_ms=None,entry_px=None,
             exit_trigger_ms=None,exit_ms=None,exit_px=None,reason=None,fees=np.nan,slippage=np.nan,
             funding=np.nan,gross=np.nan,net=np.nan,net_stress=np.nan)
    if not np.isfinite(ref) or ref<=0:
        return row
    state,event=scan(archive,symbol,origin+2000,origin+5*MIN,ref*(1-.0015),ref*(1+.0015))
    if state=="none":
        return dict(row,status="no_breakout",net=0.,net_stress=0.)
    if state!="event":
        return dict(row,status=state+"_entry_path")
    trigger,px,trade_id,_,side=event
    row.update(trigger_ms=trigger,trigger_px=px,trigger_trade_id=str(trade_id),side=side)
    state,fill=scan(archive,symbol,trigger+2000,trigger+2000+MIN+1)
    if state=="none":
        return dict(row,status="no_entry_fill",net=0.,net_stress=0.)
    if state!="event":
        return dict(row,status=state+"_entry_fill")
    entry,price,trade_id,idx,_=fill
    row.update(entry_ms=entry,entry_px=price,entry_trade_id=str(trade_id))
    row.update(fixed_exit(archive,symbol,entry,price,side))
    timeout=entry+30*MIN
    low=price*(1-(.002 if side==1 else .004))
    high=price*(1+(.004 if side==1 else .002))
    state,hit=scan(archive,symbol,entry,timeout,low,high,after_index=idx)
    if state=="none":
        reason="timeout";hit_time=timeout
    elif state=="event":
        hit_time,_,trade_id,_,hit_side=hit
        row["exit_trigger_trade_id"]=str(trade_id)
        reason="tp" if hit_side==side else "sl"
    else:
        return dict(row,status=state+"_exit_path")
    row.update(reason=reason,exit_trigger_ms=hit_time)
    state,fill=scan(archive,symbol,hit_time+2000,hit_time+2000+MIN+1)
    if state!="event":
        return dict(row,status=("unfilled" if state=="none" else state)+"_exit")
    exit_ms,exit_px,trade_id,_,_=fill
    row.update(exit_ms=exit_ms,exit_px=exit_px,exit_trade_id=str(trade_id))
    factor,n=archive.book.funding_factor(symbol,entry,exit_ms)
    if not np.isfinite(factor):
        return dict(row,status="unknown_funding")
    return dict(row,**{"status":"priced","funding_events":n}) | price_ticket(price,exit_px,side,factor)

def replay(watch,book=None,wait_for_extract=False,source_order=False):
    days=requested_days(watch)
    if book is None:
        book=prepare(watch.origin.min(),watch.origin.max())
    archive=Archive(days,book,wait_for_extract,source_order)
    rows=[]
    for i,(date,g) in enumerate(watch.groupby("date_utc",sort=True)):
        answers={}
        for w in g.itertuples():
            key=(w.origin,w.symbol,w.ref_price)
            if key not in answers:
                answers[key]=one(archive,*key)
            rows.append(dict(index=w.Index,**answers[key]))
        if i%20==0:
            print("replayed",i+1,date,flush=True)
    mode="sourceorder" if source_order else "print"
    metadata=HERE/"evidence"/(mode+"-sources.json")
    metadata.write_text(json.dumps(archive.digests,sort_keys=True,indent=2)+"\n")
    return watch.join(pd.DataFrame(rows).set_index("index"),validate="one_to_one")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--extract",action="store_true",help="verify the pinned raw archive and prepare daily extracts")
    p.add_argument("--wait-extract",action="store_true",help="join a parallel local extraction")
    p.add_argument("--source-order",action="store_true",help="alternate execution proxy for tied-price fills")
    args=p.parse_args()
    watch=pd.read_parquet(OUT/"watches.parquet")
    if args.extract: extract(watch)
    f=replay(watch,wait_for_extract=args.wait_extract,source_order=args.source_order)
    mode="sourceorder" if args.source_order else "print"
    f.to_parquet(OUT/(mode+"-ledger.parquet"),index=False)
    print(f.groupby(["schedule","selector","status"]).size().to_string())
