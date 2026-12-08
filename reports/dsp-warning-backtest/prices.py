"""Reconcile endpoint prices with native one-minute candles and selected proof of fills."""
import json
from collections import defaultdict
import numpy as np
import pandas as pd

from inputs import RT, OUT, FIVE, MIN, minutes, sha
from exact_replay import CANDLES, match_ohlcv, official_values
from adjudicate import aggregates

RAW=OUT/"raw"


def load(path,digest):
    assert sha(path)==digest,path
    return pd.read_parquet(path)


def tapes(day,wanted):
    """Select only contract windows needed by the fixed trade replay."""
    result=defaultdict(list)
    keys=set(zip(wanted.origin,wanted.symbol))

    def add(f,kind,digest,tape_origin=None):
        if tape_origin is not None:
            f=f.assign(origin=tape_origin)
        for k,g in f.groupby(["origin","coin"],sort=False):
            if k in keys:
                result[k].append((kind,digest,g))

    for base in (RAW,RT/"joint-clock",RT/"warning-issuance/transfer-source",RT/"movement-trade-clock"):
        dayfile=base/"trade-days"/f"{day}.json"
        if dayfile.exists():
            r=json.loads(dayfile.read_text())
            if r["status"]=="fetched":
                add(load(dayfile.with_suffix(".parquet"),r["selected_sha256"]),"reservoir",r["selected_sha256"])
        rec=base/"recorder/receipts.json"
        if rec.exists():
            for r in json.loads(rec.read_text())["days"]:
                if r["date"]==day:
                    add(load(rec.parent/f"{day}.parquet",r["sha256"]),"recorder",r["sha256"])
        if day=="2026-12-01":
            rec=base/"tardis/receipts.json"
            if rec.exists():
                for r in json.loads(rec.read_text()):
                    if r["status"]=="fetched" and r["symbol"] in set(wanted.symbol):
                        add(load(rec.parent/f'{r["symbol"]}.parquet',r["selected_sha256"]),"tardis",r["selected_sha256"])
        if day>"2026-11-17":
            for origin in wanted.origin.unique():
                path=base/"portal"/f"{origin}.json"
                if not path.exists():
                    continue
                r=json.loads(path.read_text())
                if r["status"]!="fetched":
                    continue
                assert r["first_timestamp"]<origin and r["last_timestamp"]>=origin+FIVE
                add(load(path.with_suffix(".parquet"),r["sha256"]),"sqd",r["sha256"],origin)
    return result


def validated(tape,symbol,origin,minute,candle,aggregate):
    # The input is one native exchange contract's five-minute print window.
    v=tape[["coin","dex","asset_class","quote_symbol","event_ms","seq","trade_id","price","size"]]
    if (v.empty or not v.coin.eq(symbol).all() or not v.dex.eq("hyperliquid").all()
        or not v.asset_class.eq("perp").all() or not v.quote_symbol.eq("USDC").all()
        or not v.event_ms.between(origin,origin+FIVE-1).all() or v.trade_id.isna().any()
        or not np.isfinite(v[["price","size"]]).all().all() or not (v[["price","size"]]>0).all().all()):
        return None,None
    v=v.sort_values(["event_ms","seq"],kind="stable")
    if v.trade_id.duplicated().any():
        fields=["trade_id","event_ms","price","size"]
        v=v.drop_duplicates(fields)
        if v.trade_id.duplicated().any():
            return None,None
    m=v[v.event_ms.between(minute,minute+MIN-1)]
    if candle is not None:
        return (m,"minute_ohlcv") if match_ohlcv(m,candle) else (None,None)
    if aggregate is not None and np.isfinite(aggregate).all() and len(v)==int(aggregate[-1]):
        if match_ohlcv(v,aggregate[:5]):
            return m,"five_minute_ohlcv_and_count"
    return None,None


def best_marks(key,who,minute,expected,agg,tapes):
    supported = [[],[]]
    for source,digest,tape in tapes:
        v, proof=validated(tape,who,key,minute,expected,agg)
        if proof is None:
            continue
        for offset,options in zip((0,2000),supported):
            prints=v[v.event_ms.ge(minute+offset)]
            if prints.empty:
                options.append((None,None,"",source,digest,proof))
            else:
                row=prints.iloc[0]
                options.append((int(row.event_ms),float(row.price),str(row.trade_id),source,digest,proof))
    result={}
    for offset,options in zip(("open","after2s"),supported):
        signatures={(row[0],row[1]) for row in options}
        record=(None,None,"","","","")
        if not signatures:
            status="unverified_trades" if tapes else "no_trade_source"
        elif len(signatures)>1:
            status="source_conflict"
        else:
            record=options[0]
            status="verified_print" if record[0] is not None else "verified_no_trade"
        result.update({offset+"_"+k:value for k,value in zip(
            ("ms","px","trade_id","source","sha256","proof","status"),(*record,status))})
    return result


def run(stage):
    p=pd.read_parquet(OUT/"endpoint-keys.parquet")
    keep=p.date.le("2026-11-17")
    p=p[keep if stage=="early" else ~keep]
    d=minutes(p.minute.min(),p.minute.max())
    data=p[["minute","instrument_id"]].merge(d,left_on=["minute","instrument_id"],right_on=["timestamp","instrument_id"],
                                            how="left",validate="one_to_one")
    stored={k:v for k,v in zip(zip(data.minute,data.instrument_id),data[CANDLES].to_numpy())
            if np.isfinite(v).all() and (v>0).all()}
    official=official_values()
    prior=aggregates(p[["origin","symbol"]].drop_duplicates())
    rows=[]
    for day,g in p.groupby("date"):
        source=tapes(day,g)
        for r in g.itertuples():
            key=(r.origin,r.symbol)
            before=stored.get((r.minute,r.instrument_id))
            aggregate=official.get(key,prior.get(key))
            got=best_marks(r.origin,r.symbol,r.minute,before,aggregate,source.get(key,[]))
            rows.append(dict(minute=r.minute,instrument_id=r.instrument_id,**got))
    result=pd.DataFrame(rows)
    result.to_parquet(OUT/f"tick-prices-{stage}.parquet",index=False)
    print(stage,len(result),result.open_status.value_counts().to_dict(),result.after2s_status.value_counts().to_dict(),flush=True)


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("era",choices=["early","late"])
    run(parser.parse_args().era)
