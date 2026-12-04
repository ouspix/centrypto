"""One fit-only state atlas for realized-risk forecasts, including order controls."""
from pathlib import Path
import sys
import joblib
import numpy as np
import pandas as pd
from sklearn.cluster import MiniBatchKMeans
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"dsp-program-continuation"))
from common import RT,DAY,MIN,months,blocks,pq
from cheap import setup,flat_design,CORE,pin

BASE=RT/"program-closeout"
OLD=RT/"program-20261203"
K=6
Q=.8
DIM=K+1

def temporal(state,observed):
    prev=np.full_like(state,K)
    elapsed=np.zeros_like(state,dtype=np.int16)
    previous=np.full(state.shape[1],K,dtype="int16")
    distinct=previous.copy()
    age=previous.copy()*0
    for j in range(len(state)):
        valid=observed[j]&(state[j]!=K)
        change=(state[j]!=previous)&valid
        distinct=np.where(~valid,K,np.where(change,previous,distinct))
        age=np.where(valid,np.where(change,1,np.minimum(age+1,288)),0)
        prev[j]=distinct
        elapsed[j]=age
        previous=np.where(valid,state[j],K)
    return prev,elapsed

def onset(state,elapsed):
    result=np.zeros_like(state,bool)
    last=np.full(state.shape[1],-12)
    for j in range(len(state)):
        use=(state[j]<K)&(elapsed[j]==1)&(j-last>=12)
        result[j]=use
        last[use]=j
    return result

def correction(train,dev,ref,y,v,x):
    residual=(y[train]-ref[train])/v[train]
    if x is None:
        return np.full(len(dev),np.quantile(residual,Q))
    # Fit scales on preceding-month observations only in the residual model.
    w=v[train]/np.mean(v[train])
    model=Ridge(10.).fit(x[train],residual,sample_weight=w)
    bias=np.quantile(residual-model.predict(x[train]),Q)
    return model.predict(x[dev])+bias

def run():
    p,o,a,d,Y,cl=setup()
    e=p["active"].ravel()
    v=p["vol"].ravel()
    scale=v*np.sqrt(61/5)
    y=Y[:,5].ravel()
    ready=cl[:,5].ravel()
    all_states=[];groups=[];transitions=[];pairs=[];results=[]; examples=[]
    for tag,a0,b,c in months():
        train=np.flatnonzero(e&(o<a0)&(np.repeat(np.arange(len(p["origin"]))%6,len(p["coins"]))==0))
        rows=np.flatnonzero(o<c)
        outer=np.flatnonzero((o>=b)&(o<c))
        px=flat_design(d,rows,a,v,CORE,CORE)
        tree=joblib.load(OLD/"ladder"/f"{tag}-rv60.joblib")[3]
        q=np.sort(np.array([m.predict(px) for m in tree]),axis=0).T
        x=np.column_stack([q,np.log1p(v[rows]),p["values"][:len(rows)//14,:,0:3].reshape(-1,3)*1e4,
                    p["values"][:len(rows)//14,:,5].ravel()])
        m=np.column_stack((np.ones((len(rows),4),bool),p["observed"][:len(rows)//14,:,0:3].reshape(-1,3),
                           p["observed"][:len(rows)//14,:,5].ravel()))
        x=np.where(m,x,0)
        scaling=StandardScaler().fit(x[train])
        z=np.clip(scaling.transform(x),-6,6)
        km=MiniBatchKMeans(n_clusters=K,n_init=3,random_state=17,batch_size=4096).fit(z[train])
        label=km.predict(z)
        distances=np.sqrt(np.sum((z-km.cluster_centers_[label])**2,axis=1))
        radii=np.array([np.quantile(distances[train][label[train]==k],.95) for k in range(K)])
        state=np.where(e[rows]&(distances<=radii[label]),label,K).astype("int16")
        previous,dur=temporal(state.reshape(-1,14),e[rows].reshape(-1,14))
        previous=previous.ravel();dur=dur.ravel()
        ons=onset(state.reshape(-1,14),dur.reshape(-1,14)).ravel()
        dev=np.flatnonzero(e[rows]&(o[rows]>=a0)&(o[rows]+61*MIN<b)&(ready[rows]>0)&(ready[rows]<b)&np.isfinite(y[rows]))
        valid=e[outer]&(o[outer]+61*MIN<c)&(ready[outer]>0)&(ready[outer]<c)&np.isfinite(y[outer])
        ref=q[:,1]*scale[rows]
        eye=np.eye(DIM,dtype="float32")
        pair_eye=np.eye(DIM**2,dtype="float32")
        nuisance=np.column_stack((np.eye(14,dtype="float32")[a[rows]],z[:,3:6]))
        # Keep equal duration and nuisance features in both sequence arms.
        fixed=np.column_stack((nuisance,np.log1p(dur)))
        prev_id=previous*DIM+state
        erased=np.minimum(previous,state)*DIM+np.maximum(previous,state)
        designs={"calibrated_tree":None,"continuous":np.column_stack((nuisance,z)),
                 "state":np.column_stack((fixed,eye[state])),
                 "ordered":np.column_stack((fixed,pair_eye[prev_id])),
                 "unordered":np.column_stack((fixed,pair_eye[erased]))}
        f=pd.DataFrame(dict(fold=tag,origin=o[outer],asset=a[outer],state=state[outer],previous=previous[outer],
            duration=dur[outer],onset=ons[outer],forecastable=e[outer],known=valid,center_distance=distances[outer],
            y=np.where(valid,y[outer],np.nan),tree_q80=np.where(e[outer],ref[outer],np.nan)))
        for k,design in designs.items():
            r=correction(dev,outer,ref,y,scale,design)
            prediction=np.maximum(0,ref[outer]+r*scale[outer])
            f[k+"_q80"]=np.where(e[outer],prediction,np.nan)
            f[k+"_loss"]=np.where(valid,pin(y[outer],prediction,Q),np.nan)
        f["day"]=f.origin//DAY
        all_states.append(f)
        for k in range(DIM):
            g=f[f.state==k]
            obs=g.loc[g.forecastable]
            events=obs.loc[obs.onset]
            groups.append(dict(fold=tag,state=k,fit_count=int((state[train]==k).sum()),
                    radius_fit=float(radii[k]) if k<K else np.nan,eligible=len(obs),outcomes=int(obs.known.sum()),
                    raw_event_detections=int((obs.duration==1).sum()),retained_onsets=len(events),
                    onset_dates=events.day.nunique(),onset_contracts=events.asset.nunique(),
                    mean_matched_rv=float(obs.y.mean()),mean_predecision_scale=float(v[outer][f.state==k].mean()) if len(g) else np.nan))
            if len(obs) and k<K:
                item=obs.sort_values(["center_distance","origin","asset"]).iloc[0]
                examples.append(dict(fold=tag,state=k,origin=int(item.origin),asset=int(item.asset),distance=item.center_distance))
        for a1 in range(DIM):
            for b1 in range(DIM):
                g=f.loc[(f.previous==a1)&(f.state==b1)&f.forecastable]
                kept=g.loc[g.onset]
                transitions.append(dict(fold=tag,previous=a1,state=b1,opportunities=len(g),outcomes=int(g.known.sum()),
                    retained_onsets=len(kept),dates=kept.day.nunique(),contracts=kept.asset.nunique()))
        print("atlas",tag,flush=True)
    tape=pd.concat(all_states,ignore_index=True)
    pq(tape,BASE/"atlas-opportunities.parquet")
    for n,vals in (("states",groups),("transitions",transitions),("examples",examples)):
        pd.DataFrame(vals).to_csv(BASE/f"atlas-{n}.csv",index=False)
    for ref,can in [("calibrated_tree","continuous"),("continuous","state"),("continuous","ordered"),("state","ordered"),("unordered","ordered")]:
        d=tape.assign(gain=tape[ref+"_loss"]-tape[can+"_loss"])
        for tag,g in d.groupby("fold"):
            daily=g.groupby("day").gain.mean()
            results.append(dict(ref=ref,arm=can,fold=tag,gain=daily.mean(),n=int(g.gain.count())))
        daily=d.groupby("day").gain.mean()
        results.extend(dict(ref=ref,arm=can,fold="all",gain=daily.mean(),n=int(d.gain.count()),**s) for s in blocks(daily.to_numpy()))
    pd.DataFrame(results).to_csv(BASE/"atlas-results.csv",index=False)
if __name__=="__main__":
    run()
