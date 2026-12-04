"""Independent closeout checks on the canonical output and all market score cells."""
import sys
import json
from pathlib import Path
import numpy as np
import pandas as pd
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"dsp-program-continuation"))
from common import RT,months,DAY,MIN,sha,dump
from atlas import temporal,onset,K
from overlap import gated,witness
from venue import ASSET,SYMBOLS
BASE=RT/"program-closeout"

def verify_venue():
    z=pd.read_parquet(BASE/"venue-opportunities.parquet")
    assert len(z)==214*288*4
    assert len(z[z.known])==246192 and not z.duplicated(["origin","contract"]).any()
    assert z.groupby(["fold","contract"]).known.sum().min()>8000
    worst=0.
    q=np.array([.5,.8,.95])
    for arm in ("vol","target_tree","target_har","zero","adapted","zero_delayed"):
        vals=z.loc[z["loss_"+arm].notna()]
        p=vals[[f"{arm}_{j}" for j in range(3)]].to_numpy()
        if not (p>=0).all() or not (np.diff(p,axis=1)>=0).all():raise ValueError("crossing quantiles")
        r=vals.y.to_numpy()[:,None]-p
        correct=np.where(r>=0,r*q,-r*(1-q)).mean(axis=1)
        worst=max(worst,float(np.max(abs(correct-vals["loss_"+arm]))))
        np.testing.assert_allclose(correct,vals["loss_"+arm],rtol=0,atol=1e-10)
    r=pd.read_csv(BASE/"venue-results.csv")
    for row in r[(r.group=="all")&(r.block==7)].itertuples():
        x=z["loss_"+row.ref]-z["loss_"+row.arm]
        score=x.groupby(z.origin//DAY).mean().mean()
        np.testing.assert_allclose(score,row.gain,atol=2e-15,rtol=0)
    return dict(venue_keys=len(z),venue_scored=int(z.known.sum()),venue_losses_verified=6*int(z.known.sum()),
                venue_max_absolute_loss_error=worst)

def verify_overlap():
    x={"open":np.full((5,1),2.),"close":np.full((5,1),2.),
       "high":np.full((5,1),2.),"low":np.full((5,1),2.),"available_at":np.full((5,1),MIN,dtype="int64")}
    for key in ("open","close","high","low"): x[key][1:3]=np.nan
    x["available_at"][1:3]=0
    a={"open":np.array([[2.]]),"close":np.array([[2.]]),"high":np.array([[3.]]),"low":np.array([[1.]]),
       "available_at":np.array([[5*MIN]]),"official":np.array([[True]])}
    for key in x:x[key]=np.repeat(x[key],14,axis=1)
    for key in a:a[key]=np.repeat(a[key],14,axis=1)
    x["available_at"][1:3,1:]=0
    a["available_at"][0,1:]=0
    a["available_at"]=a["available_at"].astype(float)
    a["available_at"][0,1:]=np.nan
    gate,_=gated(x,a)
    assert gate.sum()==1 and gate[0,0]
    first,n=witness(x,a,gate,1)
    last,m=witness(x,a,gate,-1)
    assert n==m==2 and first["high"][1,0]==3 and last["high"][2,0]==3
    assert first["low"][2,0]==1 and last["low"][1,0]==1
    a["open"][:]=2.1
    gate,_=gated(x,a)
    assert not gate.any()
    f=pd.read_parquet(BASE/"overlap-path-diagnostics.parquet")
    assert not f.duplicated(["origin","coin"]).any()
    known=f.outcome.isin(["upper","lower","neither","ambiguous"])
    for arm in ("high_earliest","high_latest"):
        assert (f.loc[known,arm].astype(str)==f.loc[known,"outcome"].astype(str)).all()
    return dict(overlap_original_outcomes_retained=int(known.sum()),overlap_key_count=len(f))

def verify_atlas():
    path=np.array([[0],[0],[1],[1],[K],[1],[2]],dtype=np.int16)
    prev,age=temporal(path,np.ones_like(path,bool))
    assert age.ravel().tolist()==[1,2,1,2,0,1,1]
    assert prev.ravel().tolist()==[K,K,0,0,K,K,1]
    assert onset(path,age).sum()==1
    d=pd.read_parquet(BASE/"atlas-opportunities.parquet")
    assert len(d)==862848 and not d.duplicated(["origin","asset"]).any()
    assert d.known.sum()==620568
    assert not (d.onset & (d.duration!=1)).any()
    s=pd.read_csv(BASE/"atlas-transitions.csv")
    assert len(s)==7*7*7
    picks=pd.read_csv(BASE/"atlas-examples.csv").merge(d[["fold","origin","asset","state","center_distance"]],
          on=["fold","origin","asset","state"],validate="one_to_one")
    nearest=d[d.forecastable&(d.state<6)].groupby(["fold","state"]).center_distance.min()
    np.testing.assert_allclose(picks.set_index(["fold","state"]).center_distance,nearest.reindex(picks.set_index(["fold","state"]).index))
    for arm in ("calibrated_tree","continuous","state","ordered","unordered"):
        g=d[d.known]
        e=g.y-g[arm+"_q80"]
        np.testing.assert_allclose(np.where(e>0,.8*e,-.2*e),g[arm+"_loss"],atol=1e-10,rtol=0)
    return dict(atlas_keys=len(d),atlas_losses_verified=5*int(d.known.sum()))

if __name__=="__main__":
    status=verify_venue()
    status.update(verify_overlap())
    status.update(verify_atlas())
    status["code_gates"]="native candle consistency; no duplicate forecast times; independent scores; chronology; coherent OHLC fixtures; onset suppression and geometric example selection"
    dump(BASE/"verification.json",status)
    print(status)
