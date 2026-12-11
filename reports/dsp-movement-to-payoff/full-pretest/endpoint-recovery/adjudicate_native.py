"""Audit independent aggregate checks and native block prefixes for every repaired endpoint."""
import json
import numpy as np
import pandas as pd
from target_windows import OUT, EVID, MIN, HOUR, CUTOFF, dataset, missing, sha

def prices_equal(a,b):
    return np.isclose(a,b,rtol=0,atol=1e-10)

def reconcile(d,bar,n=None):
    if bar is None or d.empty:return False
    o,h,l,c,v=bar
    if n is not None and len(d)!=int(n):return False
    if not np.isclose(d["size"].sum(),v,rtol=1e-8,atol=1e-8):return False
    if not prices_equal(d.loc[d.event_ms.eq(d.event_ms.min()),"price"],o).any():return False
    if not prices_equal(d.loc[d.event_ms.eq(d.event_ms.max()),"price"],c).any():return False
    for series in (d.price, d.loc[~d.liquidation,"price"] if "liquidation" in d else d.price):
        if len(series) and prices_equal(series.min(),l) and prices_equal(series.max(),h):return True
    return False

def reference(sym,start,freq):
    p=OUT/f"official-{sym}-{start}-{freq}.json"
    if not p.exists():return None
    r=json.loads(p.read_bytes()).get("rows")
    if not r:return None
    row,=r
    span={"5m":5*MIN,"1h":HOUR}[freq]
    assert row["s"]==sym and row["t"]==start and row["T"]==start+span-1<=CUTOFF
    return [float(row[k]) for k in ("o","h","l","c","v","n")]

def read_valid(path,sym):
    m=json.loads(path.with_suffix(".json").read_bytes());d=pd.read_parquet(path)
    assert sha(path)==m["sha256"] and len(d)==m["rows"] and m["symbol"]==sym
    assert (d.coin==sym).all() and d.event_ms.between(m["start"],m["end"]-1).all()
    assert np.isfinite(d[["price","size"]].to_numpy(dtype=float)).all() and (d[["price","size"]]>0).all().all()
    assert d.trade_id.notna().all()
    # A repeat receipt can describe the same print. Conflicting copies invalidate the source.
    d=d.drop_duplicates(["trade_id","event_ms","price","size"])
    assert not d.trade_id.duplicated().any()
    return m,d.sort_values(["event_ms","seq"])

def check_prefix(meta,d):
    cursor=meta["first_block"]
    prior=None
    ticks=[]
    for lo,hi in meta["queries"]:
        assert lo==cursor
        file=OUT/"header-cache"/f"{lo}-{hi}-{meta['symbol']}.json"
        for b in json.loads(file.read_bytes()):
            h=b["header"]; ts=h["timestamp"]
            assert h["number"]==cursor and (prior is None or ts>=prior)
            if prior is None:assert ts==meta["first_timestamp"]
            prior=ts;cursor+=1
            if meta["start"]<=ts<meta["end"]:
                ticks.extend((ts,int(f["tid"]),float(f["px"]),float(f["sz"])) for f in b.get("fills",[])
                             if f["crossed"] and f["coin"]==meta["symbol"] and f["time"]==ts)
    assert cursor-1==meta["last_block"] and prior==meta["last_timestamp"]
    assert sorted(ticks)==sorted(d[["event_ms","trade_id","price","size"]].itertuples(index=False,name=None))
    first=d.loc[d.event_ms>=meta["start"]+meta["offset"],"event_ms"].min()
    if pd.notna(first):assert meta["first_eligible"]==first
    else:assert meta["first_eligible"] is None

def run(df):
    ctx=json.loads((OUT/"context.json").read_bytes()); bars={(r["symbol"],r["minute"]):r for r in ctx["minutes"]}
    facts={}; checks=[]; proven=[]
    for s,t in missing(df):
        k=(s,t);r=bars[k]; base=t//(5*MIN)*(5*MIN); hour=t//HOUR*HOUR
        offset=2000 if ((df.symbol==s)&(df.origin==t)).any() else 0
        assert not (offset and ((df.symbol==s)&((df.origin+df.horizon*MIN)==t)).any())
        sources=[("matched",hour),("tardis",hour),("recorder",base),("chain",base),("sqd",base),
                 ("prefix",t)]
        accepted=[]
        for family,start in sources:
            path=OUT/(f"prefix-{s}-{t}-{offset}.parquet" if family=="prefix" else f"{family}-{s}-{start}.parquet")
            if not path.is_file():continue
            m,d=read_valid(path,s)
            if family=="prefix":check_prefix(m,d)
            minute=d[d.event_ms.between(t,t+MIN-1)]
            five=d[d.event_ms.between(base,base+5*MIN-1)]
            full_hour=m["end"]-m["start"]==HOUR
            hourly=reference(s,hour,"1h")
            hourly_ok=bool(full_hour and hourly and reconcile(d,hourly[:5],hourly[5]))
            raw_five=reference(s,base,"5m")
            five_refs=[a for a in (raw_five,r["five"],r["independent_five"]) if a is not None]
            whole=family!="prefix"
            five_ok=bool(whole and five_refs and all(reconcile(five,a[:5],a[5]) for a in five_refs))
            minute_ok=whole and reconcile(minute,r["minute_candle"])
            selected=minute[minute.event_ms>=t+offset]
            first=selected.event_ms.min()
            prefix=family=="prefix" and m["first_timestamp"]<t+offset and (
                m["last_timestamp"]>=t+MIN or (pd.notna(first) and m["last_timestamp"]>first))
            chain_ok=family in ("chain","sqd") and m["first_timestamp"]<base and m["last_timestamp"]>=base+5*MIN
            # For whole tapes require an independent completeness check plus an endpoint-minute check;
            # a complete chain slice independently proves the clock even if a venue wick differs.
            ok=(prefix or chain_ok or ((hourly_ok or five_ok) and minute_ok))
            checks.append(dict(symbol=s,minute=t,source=family,hour_ok=hourly_ok,five_ok=five_ok,minute_ok=minute_ok,
                               block_proof=bool(prefix or chain_ok),accepted=bool(ok),minute_prints_in_extract=len(minute),
                               raw_minute_extremes_match=bool(len(minute) and r["minute_candle"] and
                                prices_equal(minute.price.min(),r["minute_candle"][2]) and prices_equal(minute.price.max(),r["minute_candle"][1]))))
            if ok:
                tied=selected[selected.event_ms==first].sort_values("trade_id")
                vals=tuple(tied[["trade_id","price","size"]].itertuples(index=False,name=None))
                accepted.append((None if pd.isna(first) else int(first),vals,family))
        if accepted:
            first,vals,_=accepted[0]
            assert all((clock,prices)==(first,vals) for clock,prices,_ in accepted),(k,accepted)
            if first is None:status,low,high="empty",np.nan,np.nan
            else:
                low=min(v[1] for v in vals);high=max(v[1] for v in vals)
                status="unique" if low==high else "tied"
            facts[k]=(status,first,low,high)
            proven.append(dict(symbol=s,minute=t,offset_ms=offset,time_ms=first,status=status,price_low=low,
                               price_high=high,trade_ids="|".join(str(v[0]) for v in vals),
                               verified_by="+".join(v[2] for v in accepted)))
    pd.DataFrame(checks).to_csv(EVID/"source-checks.csv",index=False)
    pd.DataFrame(proven).to_csv(EVID/"endpoint-witnesses.csv",index=False)
    return facts,ctx
if __name__=="__main__":
    df=dataset();facts,_=run(df);print("verified",len(facts),"of",len(missing(df)))
