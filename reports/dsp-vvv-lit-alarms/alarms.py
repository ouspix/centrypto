import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"dsp-three-percent"))
from paths import COINS, PART, MAY, MIN, ROOT, RT, arr, digest, savej

EVID=HERE/"evidence"
PREV=HERE.parent/"dsp-three-percent/evidence"
DATA=RT/"three-percent"
SYMBOLS=("VVV","LIT")
GAP=60


def greedy(candidates, earliest=0):
    """First qualifying clock after each cooldown, in chronological order."""
    times=np.asarray(candidates,dtype=int)
    keep=[]
    j=times.searchsorted(earliest)
    while j<len(times):
        keep.append(times[j])
        j=times.searchsorted(times[j]+GAP)
    return np.array(keep,dtype=int)


def exact_budget(times,score,n,earliest=0):
    """Nested score sets; chronological greedy maximizes cardinality for equal holds."""
    if n==0:
        return np.empty(0,dtype=int),np.inf,-1
    ordered=np.lexsort((times,-score))
    lo,hi=0,len(times)
    while lo<hi:
        mid=(lo+hi)//2
        keep=greedy(np.sort(times[ordered[:mid]]),earliest)
        if len(keep)<n: lo=mid+1
        else: hi=mid
    keep=greedy(np.sort(times[ordered[:lo]]),earliest)
    if len(keep)!=n: raise ValueError(f"Budget unavailable: {len(keep)} vs {n}")
    last=ordered[lo-1]
    return keep,float(score[last]),int(times[last])


def paired(model,vol,earliest_m,earliest_v,start):
    """One crossing per arm per completed round; clocks are observed sequentially."""
    m=np.asarray(model);v=np.asarray(vol)
    km=[];kv=[];unmatched=[]
    while True:
        mi=m.searchsorted(max(start,earliest_m));vi=v.searchsorted(max(start,earliest_v))
        if mi==len(m) or vi==len(v):
            if mi<len(m):unmatched.append(("model",int(m[mi])))
            if vi<len(v):unmatched.append(("volatility",int(v[vi])))
            break
        t=int(m[mi]);s=int(v[vi]);km.append(t);kv.append(s)
        earliest_m=t+GAP;earliest_v=s+GAP;start=max(t,s)+1
    return np.asarray(km,int),np.asarray(kv,int),unmatched


def freeze():
    assert digest(HERE/"PROTOCOL.md")==(HERE/"PROTOCOL.sha256").read_text().split()[0]
    parent=json.loads((PREV/"alerts.json").read_text())
    assert digest(DATA/"forecasts.npy")==parent["forecasts"] and COINS==parent["coins"]
    raw=np.load(DATA/"forecasts.npy",mmap_mode="r")
    vol=np.log(pd.DataFrame(arr("close"))).diff().abs().rolling(60,min_periods=45).mean().shift(1).to_numpy()
    valid=arr("eligible")
    close=arr("close"); records=[]; budget=[]; unmatched=[]
    for symbol in SYMBOLS:
        j=COINS.index(symbol)
        q=raw[:,j,:3].astype(float)
        stay=np.exp(-np.logaddexp(0,q[:,:,0])*[2,13,45])
        mass=np.stack((stay[:,0]*(1-stay[:,1]),stay[:,0]*stay[:,1]*(1-stay[:,2])),axis=1)
        prob=mass.sum(1); up=(mass/(1+np.exp(-q[:,1:,1]))).sum(1)
        cutoff=max(.5,parent["thresholds"][j])
        observable=valid[:,j]&np.isfinite(np.roll(close[:,j],1))
        common=observable&np.isfinite(vol[:,j])
        def times(period,availability=common):
            a,b=PART[period]
            return a+np.flatnonzero(availability[a:b])
        def save(design,period,arm,ts):
            for t in ts:
                records.append(dict(design=design,period=period,alarm=arm,symbol=symbol,i=t,
                    decision_utc=pd.to_datetime(MAY+t*MIN+1000,unit="ms",utc=True),score_model=prob[t],
                    vol_bp=1e4*vol[t,j],side=1 if up[t]>=prob[t]/2 else -1,anchor=close[t-1,j]))
        prior=times("dev"); ndev=len(greedy(prior[prob[prior]>=cutoff]))
        _,cal,tie=exact_budget(prior,vol[prior,j],ndev)
        availability_count=0;last_m=last_v=last_raw=last_cal=pair_m=pair_v=0
        for period in ("early","late"):
            clocks=times(period); original=times(period,observable)
            row=greedy(original[prob[original]>=cutoff],last_raw)
            availability_count+=len(row)
            if len(row): last_raw=row[-1]+GAP
            mclocks=clocks[prob[clocks]>=cutoff]
            mt=greedy(mclocks,last_m)
            if len(mt): last_m=mt[-1]+GAP
            vt,cut,tie_outer=exact_budget(clocks,vol[clocks,j],len(mt),last_v)
            if len(vt): last_v=vt[-1]+GAP
            vclocks=clocks[(vol[clocks,j]>cal)|((vol[clocks,j]==cal)&(clocks<=tie))]
            vc=greedy(vclocks,last_cal)
            if len(vc):last_cal=vc[-1]+GAP
            pm,pv,left=paired(mclocks,vclocks,pair_m,pair_v,PART[period][0])
            for ar,ts in [("model",pm),("volatility",pv)]:
                issued=list(ts)+[t for side,t in left if side==ar]
                if issued:
                    if ar=="model":pair_m=issued[-1]+GAP
                    else:pair_v=issued[-1]+GAP
                save("paired_round",period,ar,ts)
            for ar,t in left:unmatched.append(dict(symbol=symbol,period=period,alarm=ar,i=t))
            for design,arm,ts in [("exact","model",mt),("exact","volatility",vt),
                                  ("may_frozen","model",mt),("may_frozen","volatility",vc)]:
                save(design,period,arm,ts)
            budget.append(dict(symbol=symbol,period=period,all_model_eligible=len(original),common_eligible=len(clocks),
                       former_count=len(row),matched_count=len(mt),dev_count=ndev,dev_vol_bp=cal*1e4,
                       frozen_vol_count=len(vc),paired_count=len(pm),exact_vol_bp=cut*1e4,
                       retrospective_tie_origin=tie_outer,frozen_tie_origin=tie))
        assert availability_count=={"VVV":440,"LIT":67}[symbol]
    f=pd.DataFrame(records)
    for keys,g in f.groupby(["design","alarm","symbol"]):
        assert (np.diff(np.sort(g.i))>=GAP).all()
    assert not f.duplicated(["design","period","symbol","alarm","i"]).any()
    f.to_csv(EVID/"issues.csv",index=False)
    pd.DataFrame(budget).to_csv(EVID/"budgets.csv",index=False)
    pd.DataFrame(unmatched,columns=["symbol","period","alarm","i"]).to_csv(EVID/"incomplete-rounds.csv",index=False)
    savej(EVID/"issue-seal.json",dict(protocol=digest(HERE/"PROTOCOL.md"),issues=digest(EVID/"issues.csv"),
                                      forecasts=parent["forecasts"]))
    print(pd.DataFrame(budget).to_string(index=False),flush=True)


if __name__=="__main__":
    freeze()
