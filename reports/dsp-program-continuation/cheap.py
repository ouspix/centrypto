"""Chronological benchmark ladder and matched optional-input information study."""
import argparse
import os
import joblib
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pp
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from common import OUT,DAY,MIN,attempt,months,blocks,panel
from data import GROUPS,CORE,TARGETS,HORIZONS,delayed_sources

DEPTH=dict(max_iter=25,max_leaf_nodes=15,min_samples_leaf=160,l2_regularization=1,
           early_stopping=False,random_state=17)
GROUP_FLAT=sum(GROUPS.values(),[])
QUANTILES=((.1,.5,.9),(.5,.8,.95))
ANY=["ladder","modalities"]

def setup():
    p=panel()
    n=len(p["coins"])
    origin=np.repeat(p["origin"],n)
    asset=np.tile(np.arange(n),len(p["origin"]))
    keys={k:np.load(OUT/(k+".npy"),mmap_mode="r") for k in ("values","observed","ages","targets","ready")}
    v,m,a=[keys[k] for k in ("values","observed","ages")]
    y=keys["targets"].reshape(-1,len(TARGETS))
    clock=keys["ready"].reshape(y.shape)
    return p,origin,asset,(v,m,a),y,clock

def flat_design(d,part,asset,vol,nums,flags):
    v,m,a=[x.reshape(-1,x.shape[-1]) for x in d]
    v=np.where(m[np.ix_(part,nums)],v[np.ix_(part,nums)],0)
    mask=m[np.ix_(part,flags)]
    age=np.where(mask,a[np.ix_(part,flags)],0)
    return np.column_stack((asset[part],np.log1p(vol[part]),v,mask,np.log1p(np.maximum(age,0)))).astype("float32")

def tree(x,y,w,q):
    model=HistGradientBoostingRegressor(loss="quantile",quantile=q,**DEPTH)
    return model.fit(x,y,sample_weight=w/np.mean(w))

def pin(y,p,q):
    resid=y-p
    return np.maximum(q*resid,(q-1)*resid)

def tidy(arm,target,tag,origin,asset,pred,y,known,eligible,reason,hi,flags=None):
    f=pd.DataFrame(dict(arm=arm,target=target,fold=tag,origin=origin,asset=asset,
        feature_eligible=eligible,outcome_known=known,reason=reason,high_vol=hi,y=np.where(known,y,np.nan)))
    for i,k in enumerate(pred):
        f["q"+str(i)]=np.where(eligible,k,np.nan)
    f["loss"]=np.nan
    if flags:
        for k,m in flags.items():f["has_"+k]=m
    return f

def run(mode):
    p,origin,asset,d,Y,ready=setup()
    active=p["active"].ravel()
    vol=p["vol"].ravel()
    cohort=np.repeat(np.arange(len(p["origin"]))%3==0,len(p["coins"]))
    m=d[1].reshape(-1,d[1].shape[-1])
    has={k:m[:,idx].any(axis=1) for k,idx in GROUPS.items()}
    dst=OUT/mode
    dst.mkdir(exist_ok=True)
    stats=[]
    for tag,a,b,c in months():
        basetrain=active&(origin<a)&cohort
        test=np.flatnonzero((origin>=b)&(origin<c))
        dev=np.flatnonzero((origin>=a)&(origin<b))
        high=np.array([np.quantile(vol[basetrain&(asset==i)],.75) if (basetrain&(asset==i)).any() else np.inf
                       for i in range(len(p["coins"]))])
        outer_tmp=dst/(tag+".partial")
        writer=None
        def emit(arm,target,pr,q,label,admit,test_y,ok,save_dev=None):
            nonlocal writer
            x=tidy(arm,target,tag,origin[test],asset[test],pr,test_y,ok,active[test],label,
                   vol[test]>=high[asset[test]],{k:v[test] for k,v in has.items()})
            if len(q)==1:
                x["loss"]=np.where(ok,pin(test_y,pr[0],q[0]),np.nan)
            else:
                x["loss"]=np.where(ok,np.mean([pin(test_y,v,k) for k,v in zip(q,pr)],axis=0),np.nan)
            ar=pa.Table.from_pandas(x,preserve_index=False)
            if writer is None:
                writer=pp.ParquetWriter(outer_tmp,ar.schema,compression="zstd")
            writer.write_table(ar)
            stats.append(dict(fold=tag,arm=arm,target=target,fit_rows=int(admit.sum()),
                              eligible=int(active[test].sum()),scored=int(ok.sum())))
        targets=range(len(TARGETS)) if mode=="ladder" else [1]
        try:
            for j in targets:
                target=TARGETS[j]
                release=ready[:,j]
                yy=Y[:,j].astype(np.float64)
                end=origin+HORIZONS[j]*MIN
                admit=basetrain&(end<a)&(release>0)&(release<a)&np.isfinite(yy)
                ok=active[test]&(end[test]<c)&(release[test]>0)&(release[test]<c)&np.isfinite(yy[test])
                label=np.select([~active[test],end[test]>=c,release[test]>=c,ok],
                          ["inactive","maturity","late_receipt","known"],default="missing_label")
                ti=np.flatnonzero(admit)
                if len(ti)<100:
                    raise RuntimeError(f"insufficient fit support: {tag} {target}")
                q=QUANTILES[j not in (0,2,3,4)] if mode=="ladder" else (.8,)
                factor=vol*(np.sqrt(HORIZONS[j]/5) if j>=2 else 1)
                yt=yy[ti]/factor[ti]
                train_weights=factor[ti]
                y_test=yy[test]
                def do(arm,pr):
                    pr=np.asarray(pr)
                    if j in (1,5,6):
                        pr=np.maximum(0,pr)
                    emit(arm,target,np.sort(pr,axis=0),q,label,admit,y_test,ok)
                empir=np.column_stack([np.quantile(yy[ti][asset[ti]==i],q) if (asset[ti]==i).any() else np.quantile(yy[ti],q)
                            for i in range(len(high))])
                ratio=np.column_stack([np.quantile(yt[asset[ti]==i],q) if (asset[ti]==i).any() else np.quantile(yt,q)
                            for i in range(len(high))])
                do("recent_volatility",ratio[:,asset[test]]*factor[test])
                if mode=="ladder":
                    do("empirical",empir[:,asset[test]])
                    if j in (0,2,3,4):
                        sym=np.vstack((-np.quantile(abs(yt),.8)*factor[test],np.zeros(len(test)),
                                        np.quantile(abs(yt),.8)*factor[test]))
                        do("zero_center",sym)
                    tr=flat_design(d,ti,asset,vol,CORE,CORE)
                    te=flat_design(d,test,asset,vol,CORE,CORE)
                    with attempt("CHEAP_LADDER_FIT",fold=tag,target=target,train_rows=len(ti)):
                        scaler=StandardScaler().fit(tr)
                        model=Ridge(10.).fit(scaler.transform(tr),yt,sample_weight=train_weights/np.mean(train_weights))
                        center=model.predict(scaler.transform(te))
                        residuals=yt-model.predict(scaler.transform(tr))
                        offsets=np.quantile(residuals,q)
                        do("ridge",factor[test]*(center+offsets[:,None]))
                        trees=[tree(tr,yt,train_weights,k) for k in q]
                        do("tree",np.array([model.predict(te)*factor[test] for model in trees]))
                        joblib.dump((scaler,model,offsets,trees,empir,ratio),dst/f"{tag}-{target}.joblib",compress=2)
                else:
                    arms={"core":(CORE,CORE),
                          "joint":(CORE+GROUP_FLAT,CORE+GROUP_FLAT),
                          **{k+"_mask":(CORE,CORE+idx) for k,idx in GROUPS.items()},
                          **{k+"_value":(CORE+idx,CORE+idx) for k,idx in GROUPS.items()},
                          **{"drop_"+k:(CORE+[i for i in GROUP_FLAT if i not in idx],CORE+GROUP_FLAT) for k,idx in GROUPS.items()}}
                    model_models={}
                    dtest=delayed_sources(*d)
                    for arm,(values,flags) in arms.items():
                        tr=flat_design(d,ti,asset,vol,values,flags)
                        te=flat_design(d,test,asset,vol,values,flags)
                        with attempt("MODALITY_FIT",fold=tag,arm=arm,train_rows=len(ti)):
                            model=tree(tr,yt,train_weights,.8)
                            do(arm,[model.predict(te)*factor[test]])
                            if arm=="joint" or arm.startswith("drop_"):
                                te_delay=flat_design(dtest,test,asset,vol,values,flags)
                                do(arm+"_delay",[model.predict(te_delay)*factor[test]])
                            model_models[arm]=model
                    joblib.dump(model_models,dst/f"{tag}.joblib",compress=2)
        finally:
            if writer is not None:
                writer.close()
        os.replace(outer_tmp,dst/(tag+".parquet"))
        print(mode,tag,"finished",flush=True)
    pd.DataFrame(stats).to_csv(OUT/(mode+"-fits.csv"),index=False)
    score(mode)

def score(mode):
    source=OUT/mode
    records=[]
    daily=[]
    for tag,a,b,c in months():
        frame=pd.read_parquet(source/(tag+".parquet"))
        if frame.duplicated(["target","arm","origin","asset"]).any():
            raise ValueError("duplicate historical prediction")
        for t,g in frame.groupby("target"):
            arms=dict(tuple(g.groupby("arm",sort=False)))
            pairs=[("recent_volatility",k,"all") for k in arms if k!="recent_volatility"] if mode=="ladder" else [
                   ("recent_volatility","core","all"),("core","joint","all"),("core","joint_delay","all")]
            if mode=="modalities":
                pairs += [(k+"_mask",k+"_value",pop) for k in GROUPS for pop in ("all",k)]
                pairs += [("drop_"+k,"joint",pop) for k in GROUPS for pop in ("all",k)]
                pairs += [("drop_"+k+"_delay","joint_delay","all") for k in GROUPS]
            for ref,chall,pop in pairs:
                x,z=arms[ref],arms[chall]
                np.testing.assert_array_equal(x[["origin","asset"]].to_numpy(),z[["origin","asset"]].to_numpy())
                valid=x.loss.notna().to_numpy()&z.loss.notna().to_numpy()
                if pop!="all":valid &= x["has_"+pop].to_numpy()
                gain=x.loss.to_numpy()-z.loss.to_numpy()
                day=x.origin.to_numpy()//DAY
                coin=x.asset.to_numpy()
                pairs_df=pd.DataFrame(dict(day=day[valid],coin=coin[valid],high=x.high_vol.to_numpy()[valid],
                    loss_ref=x.loss.to_numpy()[valid],loss_chall=z.loss.to_numpy()[valid],gain=gain[valid],origin=x.origin.to_numpy()[valid]))
                for dim,mask_df in [("all",pairs_df),("high_vol",pairs_df[pairs_df.high]),("lower_vol",pairs_df[~pairs_df.high]),
                                    *[(f"asset_{i:02}",q) for i,q in pairs_df.groupby("coin")]]:
                    q=mask_df.groupby("day")[["gain","loss_ref","loss_chall"]].mean()
                    records.append(dict(target=t,fold=tag,ref=ref,arm=chall,population=pop,detail=dim,rows=len(mask_df),
                       days=len(q),gain=q.gain.mean(),ref_loss=q.loss_ref.mean(),arm_loss=q.loss_chall.mean()))
                    if dim=="all":
                        daily.extend(dict(target=t,ref=ref,arm=chall,population=pop,day=int(k),gaindb=v.gain) for k,v in q.iterrows())
    pd.DataFrame(records).to_csv(OUT/(mode+"-slices.csv"),index=False)
    dates=pd.DataFrame(daily)
    dates.to_csv(OUT/(mode+"-daily.csv"),index=False)
    summaries=[]
    for (t,r,a,p),g in dates.groupby(["target","ref","arm","population"]):
        z=g.set_index("day").gaindb
        full=z.reindex(range(int(z.index.min()),int(z.index.max())+1))
        summaries.extend(dict(target=t,ref=r,arm=a,population=p,days=len(z),gain=z.mean(),**s) for s in blocks(full))
    pd.DataFrame(summaries).to_csv(OUT/(mode+"-comparisons.csv"),index=False)

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("mode",choices=ANY)
    args=cli.parse_args()
    with attempt(args.mode.upper()):
        run(args.mode)
