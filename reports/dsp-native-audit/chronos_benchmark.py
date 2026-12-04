"""Frozen peer and covariate test at a common historical decision grid."""
import hashlib
import importlib.metadata
import json
import time
import numpy as np
import pandas as pd
import torch

from audit_common import OUT,PREV,ZIP,RT,TABLE,DAY,MIN,Q,ladder,pq,avg_loss,write_csv,score_dates,split_fit
from cheap import tree

BASE=OUT/"chronos"
EXPECTED="ddcda3c7508bf2528087723e98a20707cc04b7f370ae275a9fd88078ddba4f42"
CONTEXT=128


def history():
    p,o,a,d,y,clocks=split_fit()
    target=np.where(p["observed"][:,:,0],abs(p["values"][:,:,0])*1e4,np.nan).astype("float32")
    activity=np.where(p["observed"][:,:,5],p["values"][:,:,5],np.nan).astype("float32")
    base=np.nan_to_num(target,nan=0.)
    ready=np.isfinite(target)
    def roll(x,k):
        s=np.vstack([np.zeros((1,x.shape[1])),np.cumsum(x,axis=0,dtype=float)])
        r=np.arange(1,len(x)+1)
        return s[r]-s[(r-k).clip(0)]
    samples=roll(ready,12)
    scale=np.where(samples>=6,np.sqrt(roll(base**2,12)/samples.clip(1)),np.nan).astype("float32")
    summary=[]
    for z in (target,activity,scale):
        for n in (1,12,72,128):
            count=roll(np.isfinite(z),n)
            summary.extend([roll(np.nan_to_num(z,nan=0.),n)/count.clip(1),count/n])
    design=np.stack(summary,axis=2).astype("float32")
    wide=np.repeat(design.reshape(len(target),-1),len(p["coins"]),axis=0)
    design=np.column_stack([a,design.reshape(len(o),-1),wide]).astype("float32")
    return p,o,a,target,activity,scale,design,y[:,1],clocks[:,1]


def run_model(model,inputs):
    z,_=model.predict_quantiles(inputs,prediction_length=1,quantile_levels=Q.tolist(),context_length=CONTEXT,
                                batch_size=168,cross_learning=False)
    return np.concatenate([f[:,0].numpy() for f in z])


def inference(p,target,activity,scale):
    device="cuda" if torch.cuda.is_available() else "cpu"
    torch.set_num_threads(3)
    weights=BASE/"weights/model.safetensors"
    with weights.open("rb") as f:
        assert hashlib.file_digest(f,"sha256").hexdigest()==EXPECTED
    if (BASE/"checkpoint-receipt.json").exists() and all((BASE/(mode+".parquet")).is_file()
                                                          for mode in ("own","peer","covariates")):
        print("Reusing the archived frozen Chronos outputs",flush=True)
        return
    from chronos import Chronos2Pipeline
    started=time.monotonic()
    dtype=torch.float32 if device=="cpu" else torch.bfloat16
    model=Chronos2Pipeline.from_pretrained(str(weights.parent),device_map=device,dtype=dtype,local_files_only=True)
    time0=p["origin"]
    with np.load(RT/"five-minute-14/indices.npz") as folds:
        eligible=np.sort(np.unique(np.concatenate([folds["confirmation"],folds["reserve"]])))
    ready=(time0[eligible]>=pd.Timestamp("2026-06-01",tz="UTC").value//10**6)&(time0[eligible]<pd.Timestamp("2026-12-01",tz="UTC").value//10**6)
    origins=eligible[ready&(time0[eligible]%(30*MIN)==0)]
    prior=(time0>=pd.Timestamp("2026-04-01",tz="UTC").value//10**6)&(time0<pd.Timestamp("2026-05-01",tz="UTC").value//10**6)
    test=np.flatnonzero(prior)[700]
    sl=slice(test-CONTEXT+1,test+1)
    example=target[sl].T.copy()
    altered=example.copy()
    altered[1,-12:]=20*np.nanmean(altered[1])+100
    a0=run_model(model,[example[0],example[1]])[0]
    a1=run_model(model,[altered[0],altered[1]])[0]
    p0=run_model(model,[example])[0]
    p1=run_model(model,[altered])[0]
    np.testing.assert_array_equal(a0,a1)
    dependency=float(np.max(abs(p1-p0)))
    assert dependency>1e-5
    info=dict(weights_sha256=EXPECTED,chronos=importlib.metadata.version("chronos-forecasting"),
              transformers=importlib.metadata.version("transformers"),device=device,dtype=str(dtype),
              input_length=CONTEXT,own_peer_perturbation_max=0.,group_peer_perturbation_max=dependency,
              origins=len(origins),active_models=model.quantiles)
    (BASE/"checkpoint-receipt.json").write_text(json.dumps(info,indent=2)+"\n")
    for mode in ("own","peer","covariates"):
        dest=BASE/(mode+".parquet")
        if dest.exists():
            continue
        begin=time.monotonic()
        forecasts=[]
        for start in range(0,len(origins),24):
            block=origins[start:start+24]
            group=[]
            for j in block:
                sl=slice(j-CONTEXT+1,j+1)
                if mode=="own":
                    group.extend(target[sl].T)
                elif mode=="peer":
                    group.append(target[sl].T)
                else:
                    cov={f"activity_{k:02}":activity[sl,k] for k in range(target.shape[1])}
                    cov.update({f"scale_{k:02}":scale[sl,k] for k in range(target.shape[1])})
                    group.append(dict(target=target[sl].T,past_covariates=cov))
            forecast=run_model(model,group)
            forecasts.append(np.sort(np.maximum(forecast,0),axis=1))
            if start%960==0:
                print(mode,start,len(origins),round(time.monotonic()-begin,1),flush=True)
        predictions=np.concatenate(forecasts)
        f=pd.DataFrame(dict(origin=np.repeat(time0[origins],target.shape[1]),asset=np.tile(np.arange(target.shape[1]),len(origins)),
                            q0=predictions[:,0],q1=predictions[:,1],q2=predictions[:,2]))
        assert not f.duplicated(["origin","asset"]).any()
        pq(f,dest)
        print(mode,"completed seconds",time.monotonic()-begin,flush=True)
    info["inference_elapsed_seconds"]=time.monotonic()-started
    if device=="cuda":
        info["peak_allocated_bytes"]=torch.cuda.max_memory_allocated()
    (BASE/"checkpoint-receipt.json").write_text(json.dumps(info,indent=2)+"\n")


def score(p,o,asset,target,scale,design,y,clocks):
    preds={k:pd.read_parquet(BASE/(k+".parquet")).set_index(["origin","asset"]) for k in ("own","peer","covariates")}
    key=next(iter(preds.values())).index
    month=pd.to_datetime(key.get_level_values("origin"),unit="ms",utc=True).strftime("%Y-%m")
    shape=target.shape
    vol=np.maximum(p["vol"].ravel(),1.)
    active=p["active"].ravel()
    older=np.repeat(np.arange(len(target))%3==0,shape[1])
    ids=np.load(RT/"five-minute-14/indices.npz")
    incumbent=[]
    for stage in ("confirmation","reserve"):
        ix=ids[stage]
        for name in ("stack-filtered-gru","recent-volatility"):
            q=np.load(ZIP/"predictions"/name/(stage+".npz"))["risk"].reshape(-1,3)
            z=pd.DataFrame(dict(origin=np.repeat(p["origin"][ix],shape[1]),asset=np.tile(np.arange(shape[1]),len(ix)),
                        q0=q[:,0],q1=q[:,1],q2=q[:,2],arm=name))
            incumbent.append(z)
    incumbent={name:g.drop(columns="arm").set_index(["origin","asset"]) for name,g in pd.concat(incumbent).groupby("arm")}
    all_results=[]
    for tag,a,b,c in TABLE:
        keys=key[month==tag]
        if len(keys)==0:
            continue
        tested=np.searchsorted(p["origin"],keys.get_level_values("origin"))*shape[1]+keys.get_level_values("asset").to_numpy()
        np.testing.assert_array_equal(o[tested],keys.get_level_values("origin"))
        eligible=active[tested]&(clocks[tested]>0)&(clocks[tested]<c)&(o[tested]+5*MIN<c)&np.isfinite(y[tested])
        ti=np.flatnonzero(active&older&(clocks>0)&(clocks<a)&(o+5*MIN<a)&np.isfinite(y))
        s=vol[ti]
        raw=design[ti]
        p0=np.column_stack([tree(raw,y[ti]/s,s,k).predict(design[tested])*vol[tested] for k in Q])
        risk=ladder(tag,"size5").query("arm=='tree'").set_index(["origin","asset"]).reindex(keys)
        allp={name:f.reindex(keys)[["q0","q1","q2"]].to_numpy() for name,f in {**preds,**incumbent}.items()}
        allp.update(peer_tree=np.sort(np.maximum(p0,0),axis=1),price_activity=risk[["q0","q1","q2"]].to_numpy())
        same=eligible&np.isfinite(np.stack(list(allp.values()))).all((0,2))
        f=keys.to_frame(index=False).loc[same].assign(y=y[tested][same],fold=tag)
        for k,v in allp.items():
            f[k+"_loss"]=avg_loss(y[tested][same],v[same])
        all_results.append(f)
    f=pd.concat(all_results,ignore_index=True)
    f["core"]=f.asset.map(lambda k:p["coins"][k].split(":")[-1] in {"BTC","ETH","SOL","XRP"})
    pq(f,OUT/"chronos-scores-by-opportunity.parquet")
    records=[]; bootstrap=[]
    for ref,model in [("own","peer"),("peer","covariates"),("own","covariates"),*( (j,k) for j in ("stack-filtered-gru","price_activity","peer_tree","recent-volatility") for k in ("own","peer","covariates"))]:
        z=f.assign(gain=f[ref+"_loss"]-f[model+"_loss"])
        for universe,f0 in [("all",z),("core_four",z[z.core]),("other_ten",z[~z.core])]:
            for group,v in [("all",f0),*list(f0.groupby("fold"))]:
                day=v.groupby(v.origin//DAY)[["gain",ref+"_loss",model+"_loss"]].mean()
                records.append(dict(universe=universe,period=group,ref=ref,arm=model,rows=len(v),days=len(day),
                 gain=day.gain.mean(),ref_loss=day[ref+"_loss"].mean(),arm_loss=day[model+"_loss"].mean()))
            bootstrap.append(score_dates(f0.assign(universe=universe,ref=ref,arm=model),["universe","ref","arm"],["gain"]))
    write_csv("chronos-results",pd.DataFrame(records))
    write_csv("chronos-blocks",pd.concat(bootstrap))


if __name__=="__main__":
    p,o,a,t,n,s,d,y,r=history()
    inference(p,t,n,s)
    score(p,o,a,t,s,d,y,r)
