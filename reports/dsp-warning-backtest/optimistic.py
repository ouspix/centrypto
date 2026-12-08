"""A favorable-price check for entering within the alert minute."""
import numpy as np
import pandas as pd

from inputs import OUT, FIVE, MIN, minutes
from trading_replay import BASE_FEE_BP, PRIMARY_SLIP, cash, funding, fixed_subsets


def main():
    f=pd.read_parquet(OUT/"alerts.parquet")
    d=minutes(f.origin.min()-10*MIN,f.origin.max()+FIVE+MIN)
    native=d.set_index(["timestamp","instrument_id"],verify_integrity=True)
    entry=native.reindex(pd.MultiIndex.from_arrays([f.origin,f.instrument_id]))
    exit_=native.reindex(pd.MultiIndex.from_arrays([f.origin+FIVE,f.instrument_id]))
    # Include any settlement that could possibly be crossed by an alert-minute entry and horizon-minute exit.
    f=funding(f.assign(entry_ms=f.origin+1999,exit_ms=f.origin+FIVE+MIN-1),d)
    f["native_entry_minute_low"]=entry.low.to_numpy()
    f["native_entry_minute_high"]=entry.high.to_numpy()
    f["native_exit_open"]=exit_.open.to_numpy()
    valid=(entry.low.gt(0)&entry.high.ge(entry.low)&entry.volume.gt(0)).to_numpy()
    valid&=(exit_.open.gt(0)&exit_.volume.gt(0)).to_numpy()
    # Include the potential funding credit, ignore charges and let the trade choose either endpoint.
    credit=np.minimum(f.side*f.funding_rate_times_proxy,0)/f.side
    candidates=[cash(f[f"native_entry_minute_{p}"],f.native_exit_open,f.side,credit,BASE_FEE_BP,PRIMARY_SLIP)["net"]
                for p in ("low","high")]
    f["net"]=np.maximum(*candidates).where(valid)
    f.to_parquet(OUT/"optimistic-entry.parquet",index=False)
    rows=[]
    for panel,g in f.groupby("panel"):
        for stage,part in (("all",g),*g.groupby("stage")):
            for policy,a in fixed_subsets(part):
                measured=a[a.net.notna()]
                rows.append(dict(panel=panel,stage=stage,policy=policy,alerts=len(a),valued=len(measured),
                                 net=measured.net.sum(),avg_net=measured.net.mean()))
    s=pd.DataFrame(rows)
    s.to_csv(OUT/"optimistic-entry.csv",index=False)
    print(s.query("stage=='all'").to_string(index=False),flush=True)


if __name__=="__main__":
    main()
