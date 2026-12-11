"""Chronological account scenarios for observed displacement policies."""
import heapq

import numpy as np
import pandas as pd

from shared import ar, OUT, EVID, setup_dirs, block_interval


SKIP={"cancelled","no_trigger","overlapping_stops","bracket_at_trigger","insufficient_time","no_entry","pending_barrier"}


def replay(frame,policy,ticket,start,end,keep_unknown):
    reserve=ticket*1.00045
    available=2500.
    busy=set()
    queue=[];rows=[]
    max_risk=0.
    for r in frame.sort_values(["schedule","symbol","origin"]).itertuples(index=False):
        while queue and queue[0][0]<=r.schedule:
            _,coin,delta=heapq.heappop(queue);busy.remove(coin);available+=reserve+delta
        risk=dict(origin=r.origin,symbol=r.symbol,period=r.period)
        if r.status in SKIP:
            rows.append(risk|dict(state="pass",net=0.));continue
        if r.symbol in busy or available<reserve:
            rows.append(risk|dict(state="blocked",net=0.));continue
        y=getattr(r,policy+"_net")
        exit_time=getattr(r,"bracket_exit_ms") if policy=="bracket" else r.exit_ms
        if np.isfinite(y+exit_time):
            gain=y*ticket/100
            state="priced"
            release=exit_time
        else:
            gain=0.
            state="unknown"
            release=end if keep_unknown else min(end,r.origin+8*ar.MIN)
        heapq.heappush(queue,(release,r.symbol,gain))
        busy.add(r.symbol);available-=reserve
        max_risk=max(max_risk,len(busy)*reserve)
        rows.append(risk|dict(state=state,net=gain if state=="priced" else np.nan))
    available+=sum(reserve+x[2] for x in queue)
    d=pd.DataFrame(rows)
    net=d.net.sum()
    np.testing.assert_allclose(available-2500,net,atol=1e-8)
    n=d.state.eq("unknown").sum()
    clock=1440*ar.MIN
    days=np.arange(start//clock,(end-1)//clock+1)
    daily=d.net.groupby(d.origin//clock).sum().reindex(days,fill_value=0)
    lo,hi=block_interval(daily)
    return dict(period=frame.period.iloc[0],policy=policy,ticket=ticket,unknown_reserve="period_end" if keep_unknown else "eight_minutes",
                priced=d.state.eq("priced").sum(),
                pass_before_entry=d.state.eq("pass").sum(),unknown=n,blocked=d.state.eq("blocked").sum(),
                net=net,roi_pct=net/25 if not n else np.nan,max_risk=max_risk,lo7=lo,hi7=hi)


def main():
    setup_dirs()
    d=pd.read_parquet(OUT/"continuation.parquet")
    d["schedule"]=d.entry_ms.fillna(d.trigger_ms).fillna(d.origin)
    rows=[]
    for period,g in d.groupby("period"):
        start,end=(ar.JUNE,ar.PIVOT) if period=="early" else (ar.PIVOT,ar.END)
        for ticket in (100.,200.):
            for policy in ("follow","fade","bracket"):
                for keep_unknown in (True,False):
                    rows.append(replay(g,policy,ticket,start,end,keep_unknown))
    pd.DataFrame(rows).to_csv(EVID/"continuation-accounts.csv",index=False)
    print(pd.DataFrame(rows).to_string(index=False),flush=True)


if __name__=="__main__":
    main()
