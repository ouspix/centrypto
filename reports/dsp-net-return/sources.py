"""Archived inputs and validated within-minute trade sequences."""
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RT = ROOT / ".runtime/dsp-v3"
OUT = RT / "net-return"
OUT.mkdir(exist_ok=True)
sys.path.insert(0,str(HERE.parent/"dsp-warning-backtest"))
from inputs import MIN, FIVE, CANDLES, NATIVE, checked_patch, sha, SYMBOLS, minutes
from prices import tapes, validated, official_values, aggregates
from trading_replay import cash, funding
sys.path.insert(0,str(HERE.parent/"dsp-offline-2026-12-02/direction"))
from history import native_receipts, validate_minutes

LEDGER = RT/"warning-backtest/trades-tick.parquet"
def ledger():
    expected=json.loads((HERE.parent/"dsp-warning-backtest/evidence/ledger-hashes.json").read_text())
    assert sha(LEDGER)==expected[str(LEDGER.relative_to(ROOT))]
    return pd.read_parquet(LEDGER).sort_values(["panel","origin"]).reset_index(drop=True)

def native(decision_inputs=False):
    f=ledger()
    cols=["timestamp","instrument_id","available_at",*CANDLES]
    filters=[("timestamp",">=",int(f.origin.min()-20*MIN)),("timestamp","<=",int(f.origin.max()+FIVE))]
    base=pd.read_parquet(NATIVE,columns=cols,filters=filters)
    native_receipts(base)
    correction=pd.read_parquet(checked_patch(),columns=cols+["matched_historical_receipt_ms"],filters=filters)
    if decision_inputs:
        correction=correction[correction.matched_historical_receipt_ms.notna()].copy()
    correction.available_at=correction[["available_at","matched_historical_receipt_ms"]].max(axis=1)
    data=pd.concat([base,correction[cols]]).drop_duplicates(["instrument_id","timestamp"],keep="last")
    return data[validate_minutes(data)&data.volume.gt(0)].copy()

def print_paths():
    dest=OUT/"minutes"
    dest.mkdir(exist_ok=True)
    f=ledger()
    needed=pd.concat([f[["origin","symbol","instrument_id"]].assign(minute=f.origin+i*MIN)
                      for i in range(6)]).drop_duplicates(["minute","symbol"])
    needed["origin"]=needed.minute//FIVE*FIVE
    needed["date"]=pd.to_datetime(needed.origin,unit="ms",utc=True).dt.strftime("%Y-%m-%d")
    d=native().set_index(["timestamp","instrument_id"])
    k=pd.MultiIndex.from_frame(needed[["minute","instrument_id"]])
    candles=dict(zip(k,d[CANDLES].reindex(k).to_numpy()))
    official=official_values()
    prior=aggregates(needed[["origin","symbol"]].drop_duplicates())
    for day,g in needed.groupby("date"):
        source=tapes(day,g)
        rows=[]
        for r in g.itertuples():
            key=(r.origin,r.symbol)
            expected=candles[r.minute,r.instrument_id]
            expected=expected if np.isfinite(expected).all() else None
            supported=[]
            for name,digest,tape in source.get(key,[]):
                m,proof=validated(tape,r.symbol,r.origin,r.minute,expected,official.get(key,prior.get(key)))
                if proof:
                    supported.append((m.event_ms.to_numpy('int64'),m.price.to_numpy('float64'),m.trade_id.astype('int64').to_numpy(),name,digest))
            if not supported:
                continue
            t,p,ids,name,digest=supported[0]
            if any(not(np.array_equal(t,s[0]) and np.array_equal(p,s[1])) for s in supported[1:]):
                continue
            rows.append(dict(minute=r.minute,symbol=r.symbol,t=t,p=p,ids=ids,source=name,digest=digest))
        pd.DataFrame(rows,columns=['minute','symbol','t','p','ids','source','digest']).to_parquet(dest/f"{day}.parquet",index=False)
    print("Validated requested historical minute windows",len(needed),flush=True)

if __name__=="__main__":
    print_paths()
