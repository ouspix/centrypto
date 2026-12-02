"""Reconcile late outcome evidence without modifying the registered execution tape."""
import gzip
import json
import math
from decimal import Decimal
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from capture import CASES,HERE,MIN,OUT,R,RAW,digest,save

OHLCV=["open","high","low","close","volume"]
SHORT=list("ohlcv")
FIELD={"entry":(1,"open"),"mark1":(1,"close"),"mark2":(2,"close"),"mark3":(3,"close"),"exit":(4,"close")}
BASE=R/"continuation-20261202/execution/minutes.parquet"


def load_json(path):
    return json.loads(path.read_text())


def ticks(origin,symbol):
    receipt=load_json(RAW/f"sqd-{origin}.json")
    file=RAW/f"sqd-{origin}.ndjson.gz"
    assert digest(file)==receipt["sha256"]
    fills=[]
    all_headers=[]
    with gzip.open(file,"rt") as source:
        for line in source:
            block=json.loads(line)
            n=block["header"]["number"]
            tm=block["header"]["timestamp"]
            all_headers.append((n,tm))
            for position,event in enumerate(block.get("fills",[])):
                assert event["time"]==tm
                if event["coin"]==symbol and origin<=tm<origin+5*MIN:
                    fills.append(dict(block=n,sequence=position,**event))
    heights,clock=np.array(all_headers).T
    assert clock[0]<origin and clock[-1]>=origin+5*MIN
    # SQD omits some empty heights across an L1 pause. Keep that uncertainty
    # observable. Redundant venue totals independently verify each admitted tape.
    gaps=int((np.diff(heights)-1).sum())
    assert gaps==receipt["missing_header_heights"] and (np.diff(clock)>=0).all()
    frame=pd.DataFrame(fills)
    if frame.empty:
        return frame,receipt,gaps
    assert (frame.px>0).all() and (frame.sz>0).all()
    by_id=frame.groupby("tid")
    assert (by_id[["time","px","sz","block"]].nunique()==1).all().all()
    takers=frame[frame.crossed].copy()
    assert not takers.tid.duplicated().any() and len(takers)==frame.tid.nunique()
    takers["minute"]=takers.time//MIN*MIN
    return takers,receipt,gaps


def candle(trades):
    if len(trades)==0:
        return None
    return dict(open=float(trades.px.iloc[0]),high=float(trades.px.max()),low=float(trades.px.min()),
                close=float(trades.px.iloc[-1]),volume=float(sum(Decimal(str(x)) for x in trades.sz)),count=len(trades))


def native_five(row):
    live=load_json(RAW/f"native-{row.sym}-{row.origin}-5m.json")
    past=load_json(R/"november-gap/raw"/f"5m-{row.sym}.json")
    a=[x for x in live["rows"] if x["t"]==row.origin]
    b=[x for x in past["rows"] if x["t"]==row.origin]
    assert a==b
    if not a:
        return {},None
    x=a[0]
    assert len(a)==1 and x["s"]==row.sym and x["i"]=="5m" and x["T"]==row.origin+5*MIN-1
    return dict(zip(OHLCV+[ "count"],[float(x[c]) for c in SHORT]+[x["n"]])),int(pd.Timestamp(past["retrieved"]).timestamp()*1000)


def matches(first,second):
    return (len(first)==len(second) and all(first[k]==second[k] for k in ("open","high","low","close","count"))
            and math.isclose(first["volume"],second["volume"],rel_tol=0,abs_tol=1e-6))


def august_archives(origin):
    a=pd.read_parquet(RAW/"reservoir-ticks.parquet")
    b=pd.read_parquet(RAW/"ironflow-ticks.parquet")
    ta=a[(a.crossed)&(a.t>=origin)&(a.t<origin+5*MIN)].sort_values("trade_id")
    tb=b[(b.t>=origin)&(b.t<origin+5*MIN)].sort_values("tid")
    assert set(ta.asset_class)=={"perp"} and set(tb.market)=={"TRUMP-PERP"}
    assert len(ta)==len(tb) and ta.trade_id.nunique()==len(ta)
    for k,j in (("t","t"),("trade_id","tid"),("price","price"),("size","size")):
        np.testing.assert_array_equal(ta[k].to_numpy(dtype=float),tb[j].to_numpy(dtype=float))
    values=tb.sort_values("seq").rename(columns=dict(t="time",price="px",size="sz"))
    values["minute"]=values.time//MIN*MIN
    meta={"received_ms":max(load_json(RAW/f"{s}-ticks.json")["received_ms"] for s in ("reservoir","ironflow"))}
    return values,meta


def publish_once(frame,path):
    if path.exists():
        pd.testing.assert_frame_equal(pd.read_parquet(path),frame,check_exact=True)
        return
    temporary=path.with_suffix(".new.parquet")
    frame.to_parquet(temporary,index=False)
    temporary.rename(path)


def reconstructed():
    recorder=load_json(RAW/"recorder-db.json")
    vps=load_json(RAW/"vps-db.json")
    db=duckdb.connect()
    outcomes=[];minutes=[];deltas=[];legs=[];window=[];market_rows=[]
    for row in CASES.itertuples():
        o=row.origin
        if row.sym=="TRUMP":
            archived,meta=august_archives(o)
            if (RAW/f"sqd-{o}.json").exists():
                tape,receipt,gaps=ticks(o,row.sym)
                assert set(tape.tid)==set(archived.tid)
            else:
                tape,receipt,gaps=archived,meta,None
        else:
            tape,receipt,gaps=ticks(o,row.sym)
        actual=candle(tape)
        native,native_receipt=native_five(row)
        validated=bool(native and actual and matches(actual,native))
        if native and not validated:
            raise ValueError(f"{row.sym} {o}: trade tape disagrees with official five-minute candle")
        key=f"{row.sym}-{o}"
        rec=pd.DataFrame(recorder["cases"][key]["candle_observation"])
        vp=pd.DataFrame(vps["cases"][key]["MarketCandleObservation"])
        if len(rec) or len(vp):
            common=["t","o","h","l","c","v","receipt","recorded_at","source"]
            pd.testing.assert_frame_equal(rec[common].sort_values(common).reset_index(drop=True),
                                          vp[common].sort_values(common).reset_index(drop=True),check_dtype=False)
        original=db.execute("select * from read_parquet(?) where instrument_id=? and timestamp>=? and timestamp<? order by timestamp",
                            [str(BASE),row.coin,o,o+5*MIN]).df().set_index("timestamp")
        period={}
        for j in range(5):
            t=o+j*MIN
            bar=candle(tape[tape.minute==t]) if len(tape) else None
            records=rec[rec.t==t].sort_values("receipt") if len(rec) else rec
            old=original.loc[t] if t in original.index else None
            reference=None if not len(records) else records.iloc[-1]
            candidate=bool(bar and validated)
            tick_source="Reservoir and Ironflow matched native trade IDs" if row.sym=="TRUMP" and gaps is None else "SQD HyperCore fills"
            pm=dict(origin=o,symbol=row.sym,timestamp=t,source=tick_source,trade_count=bar["count"] if bar else 0,
                    block_height_gaps=gaps,official_5m_ohlcv_and_count=validated,
                    vintage_count=len(records),distinct_minute_opens=records.o.nunique() if len(records) else 0,
                    first_receipt=records.receipt.min() if len(records) else None,last_receipt=records.receipt.max() if len(records) else None,
                    vintage_source=reference["source"] if reference is not None else None,
                    baseline_present=old is not None,eligible_full_minute=candidate)
            for col,s in zip(OHLCV,SHORT):
                pm["fill_"+col]=bar[col] if bar else None
                pm["db_"+col]=reference[s] if reference is not None else None
                pm["baseline_"+col]=old[col] if old is not None else None
            pm["disputed_fields"]=",".join(col for col,s in zip(OHLCV,SHORT) if reference is not None and bar and not math.isclose(reference[s],bar[col],rel_tol=0,abs_tol=1e-6))
            matching=records
            if len(records) and bar:
                # Match complete reported OHLCV. Parse the decimal source values to
                # a common representation without allowing a volume tolerance.
                for col,s in zip(OHLCV,SHORT):
                    matching=matching[matching[s]==bar[col]]
            else:
                matching=records.iloc[:0]
            matched=matching.receipt.min() if len(matching) else None
            after=matching[matching.receipt>=t+MIN] if len(matching) else matching
            matched_after=after.receipt.min() if len(after) else None
            pm["matched_historical_receipt_ms"]=matched
            pm["matched_postclose_receipt_ms"]=matched_after
            deltas.append(pm)
            if candidate and old is None:
                minutes.append(dict(instrument_id=row.coin,timestamp=t,**{c:bar[c] for c in OHLCV},interval_ms=MIN,
                       available_at=max(t+MIN,matched) if matched is not None else t+MIN,
                       matched_historical_receipt_ms=matched,matched_postclose_receipt_ms=matched_after,
                       source="SQD HyperCore fills reconciled to official native 5m",
                       availability="closed-bar clock plus any later earliest exact-vintage historical receipt; outcome-only",
                       archival_retrieval_ms=receipt["received_ms"],native_5m_retrieval_ms=native_receipt,
                       original_recorder_last_receipt_ms=pm["last_receipt"]))
            period[t]=(old,bar if candidate else None)
            if bar and old is not None:
                for col in OHLCV:
                    # Individual within-block trade order can vary between archive
                    # providers. Expose differences, never overwrite a frozen price.
                    if not math.isclose(bar[col],old[col],rel_tol=0,abs_tol=1e-6):
                        market_rows.append(dict(origin=o,symbol=row.sym,timestamp=t,field=col,original=float(old[col]),fill=bar[col]))
        outcome=dict(origin=o,coin=row.coin)
        for field,(j,col) in FIELD.items():
            old,fresh=period[o+j*MIN]
            price,source,available=None,"unresolved",None
            if old is not None:
                price,source=float(old[col]),"frozen original historical minute"
            elif fresh:
                price,source,available=fresh[col],"SQD native fills reconciled to official five-minute OHLCV and count",receipt["received_ms"]
            elif field=="exit" and native:
                price,source,available=native["close"],"official native five-minute close only",native_receipt
            outcome[field]=price
            legs.append(dict(origin=o,coin=row.coin,field=field,price=price,evidence=source,receipt_ms=available))
        window.append(dict(origin=o,symbol=row.sym,official_5m_present=bool(native),official_5m_receipt_ms=native_receipt,
            fills_5m=actual["count"] if actual else 0,official_5m_trade_count=native.get("count"),
            fill_volume=(actual or {}).get("volume"),official_5m_volume=native.get("volume"),
            verified_ohlcv_and_count=validated,block_height_gaps=gaps,tape_received_ms=receipt["received_ms"],
            recorder_native_versions=len(rec),vps_native_versions=len(vp),adjudicated_entry=outcome["entry"],adjudicated_exit=outcome["exit"]))
        outcomes.append(outcome)
    out=pd.DataFrame(outcomes)
    publish_once(out,OUT/"outcomes.parquet")
    publish_once(pd.DataFrame(minutes),OUT/"minute-corrections.parquet")
    pd.DataFrame(deltas).to_csv(HERE/"minute-evidence.csv",index=False)
    pd.DataFrame(legs).to_csv(HERE/"field-evidence.csv",index=False)
    pd.DataFrame(window).to_csv(HERE/"cases.csv",index=False)
    pd.DataFrame(market_rows,columns=["origin","symbol","timestamp","field","original","fill"]).to_csv(HERE/"archive-differences.csv",index=False)
    db.close()
    return out


if __name__=="__main__":
    print(reconstructed().to_string(index=False))
