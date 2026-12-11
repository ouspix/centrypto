"""Amend missing endpoints and replay every unchanged submitted order in chronology."""
from pathlib import Path
import sys
import json
import numpy as np
import pandas as pd
from target_windows import STUDY, ROOT, OUT, EVID, MIN, dataset, missing, dump, sha
from adjudicate_native import run
sys.path.insert(0,str(STUDY))
import strict_dense as st

def recover(df):
    facts,ctx=run(df)
    assert set(facts)==set(missing(df))
    factors={(r["symbol"],r["origin"]):r["factor"] for r in ctx["factors"]}
    df=df.copy()
    df["before_status"]=df.status
    for i,r in df.iterrows():
        if (r.symbol,r.origin) not in factors:continue
        for leg,t in (("entry",r.origin),("exit",r.origin+r.horizon*MIN)):
            if (r.symbol,t) in facts:
                assert r[leg+"_status"] not in ("unique","tied","empty")
                for col,v in zip(("status","time","low","high"),facts[r.symbol,t]):
                    df.at[i,leg+"_"+col]=v
        states=(df.at[i,"entry_status"],df.at[i,"exit_status"])
        df.at[i,"factor"]=factors[r.symbol,r.origin]
        if states[0]=="empty":df.at[i,"status"]="cancelled"
        else:
            assert all(s in ("unique","tied") for s in states)
            assert np.isfinite(df.at[i,"factor"])
            df.at[i,"status"]="bounded" if "tied" in states else "unique"
    return df

def main():
    before=dataset()
    df=recover(before)
    assert len(df)==len(before) and len(df[df.original_admission=="unknown"])==10
    scores=[];books=[]
    for arm in ("J0","J1"):
        for seed in (17,29,43):
            for ix,period in ((3,"early"),(4,"late")):
                orders=df[(df.model==arm)&(df.seed==seed)&(df.period==period)].sort_values("origin").copy()
                orders["h"]=orders.horizon.map({h:i for i,h in enumerate(st.HORIZONS)})
                orders["side"]=orders.side.map({"long":0,"short":1})
                assert orders.origin.is_unique
                for scenario in ("base","stress5"):
                    traces=[]
                    for bound,panel in zip(("lower","upper"),st.corner_panels(orders,scenario)):
                        meta=dict(model=arm,seed=seed,period=period,scenario=scenario,bound=bound)
                        res,trace=st.account(orders,panel,period,scenario,st.CUTS[ix],st.CUTS[ix+1])
                        alt,alt_trace=st.account(orders,panel,period,scenario,st.CUTS[ix],st.CUTS[ix+1],keep_unknown=False)
                        pd.testing.assert_frame_equal(trace,alt_trace)
                        assert res["unknown"]==0 and np.isclose(res["net"],25*res["roi_pct"])
                        assert res["orders"]==res["priced"]+res["blocked"]+res["cancelled"]
                        trace["symbol"]=orders.symbol.to_numpy()
                        trace["original_admission"]=orders.original_admission.to_numpy()
                        trace["endpoint_status"]=orders.status.to_numpy()
                        exact=int((trace.status.eq("priced") & trace.endpoint_status.eq("unique")).sum())
                        scores.append(meta|res|dict(exact=exact,bounded=res["priced"]-exact,
                               newly_admitted=int((trace.status.eq("priced")&trace.original_admission.eq("blocked")).sum())))
                        books.append(trace.assign(**meta));traces.append(trace)
                    assert traces[0].status.equals(traces[1].status)
                    priced=traces[0].status.eq("priced")
                    assert (traces[0].loc[priced,"net"]<=traces[1].loc[priced,"net"]+1e-10).all()
    scores=pd.DataFrame(scores)
    book=pd.concat([b for b in books if not b.empty],ignore_index=True)
    ref=pd.read_csv(STUDY/"evidence/submission-strict-accounts.csv")
    same=scores[(scores.period=="early")|(scores.seed!=17)].merge(ref[ref.reservation=="period_end"],
                  on=["model","seed","period","scenario","bound"],suffixes=("","_old"),validate="one_to_one")
    assert len(same)==40
    for k in ("net","priced","blocked","unknown","roi_pct"):np.testing.assert_allclose(same[k],same[k+"_old"])
    known=pd.read_parquet(OUT.parent/"submission-strict-orders.parquet",filters=[("reservation","==","period_end")])
    known=known[known.status=="priced"].merge(book,on=["model","period","scenario","seed","bound","origin","coin","horizon"],
                         suffixes=("_old",""),validate="one_to_one")
    assert known.status.eq("priced").all()
    np.testing.assert_allclose(known.net_old,known.net)
    scores.to_csv(EVID/"accounts.csv",index=False)
    book.to_parquet(OUT/"recovered-orders.parquet",index=False)
    df.to_csv(EVID/"recovered-status.csv",index=False)
    selected=book[(book.seed==17)&(book.original_admission.isin(["unknown","blocked"]))&(book.status=="priced")]
    a=selected.pivot_table(index=["model","symbol","origin","original_admission","endpoint_status"],columns=["scenario","bound"],values="net")
    a.columns=["_".join(v) for v in a.columns]
    a=a.reset_index()
    a["origin_utc"]=pd.to_datetime(a.origin,unit="ms",utc=True)
    a.to_csv(EVID/"recovered-orders.csv",index=False)
    print(scores.query("seed==17")[["model","period","scenario","bound","priced","blocked","unknown","newly_admitted","net","roi_pct"]].to_string(index=False))
    files=list(OUT.glob("*.json"))+list(OUT.glob("*.parquet"))+list(EVID.glob("*.csv"))
    for d in ("submission-strict.json","submission-manifest.json","submission-strict-status.csv"):
        files.append(STUDY/"evidence"/d)
    if (OUT/"header-cache").exists():files.extend((OUT/"header-cache").glob("*.json"))
    dump(EVID/"manifest.json",dict(files={str(p.relative_to(ROOT)):sha(p) for p in sorted(files)},
                                   historical_cutoff="2026-12-01T07:40:00Z",fixed_capital_usdc=2500,
                                   priced_rows_unchanged=len(known),complete_accounts=len(scores)))
if __name__=="__main__":main()
