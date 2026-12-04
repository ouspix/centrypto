"""Attribute the existing hour-risk gain and validate its exact fallback policy."""
import hashlib
import time
import numpy as np
import pandas as pd

from desk_common import OUT,DAY,MIN,Q,TABLE,pq,csv,ladder,quantiles,avg_loss,score_dates,accepted
from dsp_frontends import native_core,scattering,fit_predict
from native import pin_bounds

KEY=["origin","asset"]
ARMS=["reference","core","flags","A"]


def risk_frame():
    p,o,a,y,t,core,vol,active,bars=native_core()
    simple,_,_,gate=scattering(p["values"][:,:,0]*10000.,p["observed"][:,:,0])
    simple=simple.reshape(len(core),-1)
    designs={"core":core,"flags":np.column_stack([core,simple[:,1::2]]),"A":np.column_stack([core,simple])}
    scale=vol*np.sqrt(61/5)
    support=active&gate.ravel()
    original=pd.read_parquet(accepted("scattering-predictions.parquet")).set_index(KEY)
    floors=pd.read_parquet(accepted("bounds-opportunities.parquet"),columns=[*KEY,"ref","native_rv_floor"],
                           filters=[("ref","==","har")]).set_index(KEY)
    stats=[]
    rows=[]
    for tag,a0,b,c in TABLE:
        common=support&(t>0)&np.isfinite(y)
        fit=np.flatnonzero(common&(bars%3==0)&(o+61*MIN<a0)&(t<a0))
        te=np.flatnonzero((o>=b)&(o+61*MIN<c)&active)
        use=support[te]
        known=(t[te]>0)&(t[te]<c)&np.isfinite(y[te])
        f=pd.DataFrame(dict(origin=o[te],asset=a[te],fold=tag,y=np.where(known,y[te],np.nan),
                            support=use,known=known))
        key=pd.MultiIndex.from_frame(f[KEY])
        frozen=ladder(tag,"rv60").query("arm=='tree'").set_index(KEY).reindex(key)
        f["high_vol"]=frozen.high_vol.to_numpy()
        np.testing.assert_array_equal(f.y.to_numpy(),frozen.y.to_numpy())
        f["floor"]=floors.reindex(key).native_rv_floor.to_numpy()
        p0=quantiles(frozen)
        assert np.isfinite(p0).all() and np.isfinite(f.floor).all()
        f[[f"reference_{i}" for i in range(3)]]=p0
        for arm,x in designs.items():
            begin=time.monotonic()
            pred=fit_predict(x,y,scale,fit,te[use],Q)
            full=np.full_like(p0,np.nan)
            full[use]=pred
            f[[f"{arm}_{i}" for i in range(3)]]=full
            stats.append(dict(fold=tag,arm=arm,training_rows=len(fit),training_key_sha256=hashlib.sha256(
                np.column_stack([o[fit],a[fit]]).astype("<i8").tobytes()).hexdigest(),
                comparisons=int((use&known).sum()),forecasts=int(use.sum()),seconds=time.monotonic()-begin))
        same=use&known
        dated=original.reindex(key[same])
        assert dated.fold.eq(tag).all() and dated.y.notna().all()
        np.testing.assert_array_equal(dated.y.to_numpy(),f.y.to_numpy()[same])
        pred=f[[f"A_{i}" for i in range(3)]].to_numpy()
        np.testing.assert_allclose(dated[["A50","A80","A95"]].to_numpy(),pred[same],rtol=0,atol=2e-10)
        expanded=np.where(use[:,None],pred,p0)
        f[[f"combined_{i}" for i in range(3)]]=expanded
        for arm in [*ARMS,"combined"]:
            f[arm+"_loss"]=avg_loss(f.y.to_numpy(),f[[f"{arm}_{i}" for i in range(3)]].to_numpy())
        lo,hi=pin_bounds(p0,expanded,f.floor.to_numpy())
        nl,nh=pin_bounds(p0,expanded,np.zeros(len(f)))
        f["gain"]=f.reference_loss-f.combined_loss
        f["bound_low"]=np.where(known,f.gain,lo)
        f["bound_high"]=np.where(known,f.gain,hi)
        f["nonnegative_low"]=np.where(known,f.gain,nl)
        f["nonnegative_high"]=np.where(known,f.gain,nh)
        assert (f.loc[~f.support,["bound_low","bound_high","nonnegative_low","nonnegative_high"]]==0).all().all()
        rows.append(f)
        print(tag,"A reproduction exact",int(same.sum()),"native fallback",int((~use&known).sum()),flush=True)
    csv("multiscale-fit",pd.DataFrame(stats))
    return pd.concat(rows,ignore_index=True)


def report(f):
    paired=f[f.support&f.known]
    assert len(paired)==555636 and int((~f.support&f.known).sum())==64932
    earlier=(paired.reference_loss-paired.A_loss).groupby(paired.origin//DAY).mean().mean()
    np.testing.assert_allclose(earlier,.06106423479484723,rtol=0,atol=1e-10)
    outputs=[]
    blocks=[]
    for ref,arm in [("reference","core"),("core","flags"),("flags","A"),("reference","A"),("reference","combined")]:
        z=f[f.known] if arm=="combined" else paired
        z=z.assign(step=z[ref+"_loss"]-z[arm+"_loss"])
        groups=[("all",z),("high_vol",z[z.high_vol]),("other_vol",z[~z.high_vol])]
        groups.extend((k,g) for k,g in z.groupby("fold"))
        for scope,g in groups:
            daily=g.groupby(g.origin//DAY)[[ref+"_loss",arm+"_loss","step"]].mean()
            outputs.append(dict(ref=ref,arm=arm,scope=scope,rows=len(g),days=len(daily),
                                ref_loss=daily[ref+"_loss"].mean(),arm_loss=daily[arm+"_loss"].mean(),gain=daily.step.mean()))
        blocks.append(score_dates(z.assign(ref=ref,arm=arm),["ref","arm"],["step"]))
    csv("multiscale-comparisons",pd.DataFrame(outputs))
    csv("multiscale-blocks",pd.concat(blocks))
    scopes=[("all",f),("high_vol",f[f.high_vol]),("other_vol",f[~f.high_vol]),*list(f.groupby("fold"))]
    metrics=["bound_low","bound_high","nonnegative_low","nonnegative_high"]
    coverage=[]; calibration=[]
    for scope,g in scopes:
        rec=dict(scope=scope,mature=len(g),native=int(g.known.sum()),supported=int(g.support.sum()),
                 supported_native=int((g.known&g.support).sum()),fallback_native=int((g.known&~g.support).sum()))
        rec.update(g.groupby(g.origin//DAY)[metrics].mean().mean().to_dict())
        coverage.append(rec)
        z=g[g.known]
        for arm in ("reference","combined","A","flags","core"):
            a=z if arm in {"reference","combined"} else z[z.support]
            u=a[[f"{arm}_{i}" for i in range(3)]].to_numpy()
            y=a.y.to_numpy()
            day=a.origin//DAY
            for i,level in enumerate(Q):
                under=pd.Series(y<u[:,i]).groupby(day.to_numpy()).mean().mean()
                through=pd.Series(y<=u[:,i]).groupby(day.to_numpy()).mean().mean()
                calibration.append(dict(scope=scope,arm=arm,quantile=level,rows=len(a),strict_under=under,inclusive=through,
                    average_p95_p50_width=pd.Series(u[:,2]-u[:,0]).groupby(day.to_numpy()).mean().mean()))
    csv("multiscale-coverage-bounds",pd.DataFrame(coverage))
    csv("multiscale-calibration",pd.DataFrame(calibration))
    pq(f,OUT/"multiscale-opportunities.parquet")


if __name__=="__main__":
    report(risk_frame())
