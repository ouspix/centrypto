"""Reconcile both sleeves and show how often a confirmed 3% move survived both stops."""
import heapq
import json

import numpy as np
import pandas as pd

from extract_windows import EVID, RUN, digest

CAPITAL=2500.
RESERVE=100.045


def account(legs):
    free={1:CAPITAL/2,-1:CAPITAL/2}
    minimum=min(free.values())
    releases=[]
    taken=blocked=0
    for (t,_),g in legs.sort_values(["entry_ms","symbol"]).groupby(["entry_ms","symbol"],sort=True):
        while releases and releases[0][0]<=t:
            _,side,value=heapq.heappop(releases)
            free[side]+=value
        if min(free.values())<RESERVE:
            blocked+=1
            continue
        assert sorted(g.side)==[-1,1]
        for r in g.itertuples():
            free[r.side]-=RESERVE
            heapq.heappush(releases,(r.exit_ms,r.side,RESERVE+r.net))
        minimum=min(minimum,*free.values())
        taken+=1
    for _,side,value in releases:
        free[side]+=value
    net=sum(free.values())-CAPITAL
    if not blocked:
        np.testing.assert_allclose(net,legs.net.sum(),atol=1e-8)
    return dict(start_capital=CAPITAL,taken=taken,blocked=blocked,min_free_one_sleeve=minimum,
                known_subset_end=sum(free.values()),known_subset_net=net,known_subset_return_pct=net/CAPITAL*100)


def main():
    meta=json.loads((EVID/"sources.json").read_text())
    for table in ("legs","pairs"):
        assert meta["runtime_results"][table]==digest(RUN/(table+".parquet"))
    pairs=pd.read_parquet(RUN/"pairs.parquet")
    legs=pd.read_parquet(RUN/"legs.parquet")
    obs=pd.read_parquet(RUN.parent/"alerts.parquet",filters=[("task","=","open"),("arm","=","expanded"),
                    ("probability",">=",.5)])[["origin","coin","duration","event","known"]].rename(columns={"coin":"symbol"})
    assert len(obs)==924 and not obs.duplicated(["origin","symbol"]).any()
    obs["observed_move"]=np.where(~obs.known,"unknown",
                               np.where((obs.event>0)&(obs.duration<=60),"touched","no_touch"))
    f=pairs.merge(obs,on=["origin","symbol"],validate="many_to_one")
    keys=["mode","slip_bp","origin","symbol"]
    closed=legs.groupby(keys,as_index=False).exit_ms.max().rename(columns={"exit_ms":"last_exit_ms"})
    f=f.merge(closed,on=keys,validate="one_to_one")
    f["closed_before_touch_bar"]=((f.status=="priced") & (f.observed_move=="touched") &
                                  (f.last_exit_ms<f.origin+(f.duration-1)*60000))
    ac=[]; mechanism=[]
    for (mode,slip),g in f.groupby(["mode","slip_bp"]):
        for period,z in [("pooled",g),*g.groupby("period")]:
            keep=z[z.status=="priced"]
            l=legs[(legs.slip_bp==slip)&(legs["mode"]==mode)].merge(keep[["origin","symbol"]],
                                               on=["origin","symbol"],validate="many_to_one")
            ac.append(dict(mode=mode,period=period,slip_bp=slip,omitted_unresolved=int(z.status.eq("unknown").sum()))
                      |account(l))
            for label,v in z.groupby("observed_move"):
                p=v[v.status=="priced"]
                mechanism.append(dict(mode=mode,period=period,slip_bp=slip,original_move=label,
                    alerts=len(v),fully_priced=len(p),any_tp=p.exit_pattern.str.contains("tp").sum(),
                    both_sl=p.exit_pattern.eq("sl+sl").sum(),
                    both_stopped_before_touch_bar=(p.exit_pattern.eq("sl+sl") & p.closed_before_touch_bar).sum(),
                    win=p.net.gt(0).sum(),known_net=p.net.sum(min_count=1)))
    pd.DataFrame(ac).to_csv(EVID/"conditional-account.csv",index=False)
    pd.DataFrame(mechanism).to_csv(EVID/"movement-vs-exits.csv",index=False)
    print(pd.DataFrame(ac).to_string(index=False),flush=True)


if __name__=="__main__":
    main()
