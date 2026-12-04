"""Fixed native RV bounds, endpoint-only returns and native Binance pooling."""
import unittest
import numpy as np
import pandas as pd

from audit_common import OUT,PREV,PARITY,RT,TABLE,CUT,Q,MIN,DAY,pq,ladder,quantiles,avg_loss,cut_array,write_csv,score_dates,replay
from history import load_panel


def pin_bounds(control,tree,floor):
    knots=np.maximum(np.column_stack([floor,control,tree]),floor[:,None])
    v=knots[:,:,None]
    e0=v-control[:,None,:]
    e1=v-tree[:,None,:]
    gain=(np.maximum(e0*Q,e0*(Q-1))-np.maximum(e1*Q,e1*(Q-1))).mean(axis=2)
    return gain.min(1),gain.max(1)


def rv_floor(x,first,coin,cut):
    first_open=np.where((x["available_at"][first,coin]>0)&(x["available_at"][first,coin]<cut),x["open"][first,coin],np.nan)
    last=np.log(first_open)
    last_tick=np.full(len(first),-1)
    var=np.zeros(len(first))
    bridge=np.zeros(len(first),dtype="int16")
    for step in range(60):
        ix=first+step
        t=x["available_at"][ix,coin]
        observed=(t>0)&(t<cut)
        price=np.log(x["close"][ix,coin])
        n=step-last_tick
        pair=observed&np.isfinite(last)
        var[pair]+=(price[pair]-last[pair])**2/n[pair]
        bridge[pair&(n>1)]+=1
        last[observed]=price[observed]
        last_tick[observed]=step
    return 10000*np.sqrt(var),bridge


def bounds(t0,x,p):
    har=pd.read_parquet(PREV/"har-rv-opportunities.parquet").set_index(["origin","asset"])
    v=np.load(PARITY/"labels.npz")
    old=pd.read_csv(PARITY/"frozen-scores.csv").query("population=='combined' and target=='rv60'").set_index(["study","ref","arm","scope","scenario"])
    scopes=[]
    rows=[]
    for tag,a,b,c in TABLE:
        f=ladder(tag,"rv60")
        instances={arm:z.set_index(["origin","asset"]).sort_index() for arm,z in f.groupby("arm")}
        anchor=instances["tree"].reset_index()
        aa=anchor.asset.to_numpy()
        oo=anchor.origin.to_numpy()
        pi=np.searchsorted(v["origin"],oo)
        np.testing.assert_array_equal(v["origin"][pi],oo)
        mature=oo+61*MIN<c
        prices=np.isfinite(quantiles(anchor)).all(1)
        orig=anchor.y.to_numpy(dtype=float)
        no_path=~np.isfinite(orig)
        parity_y=v["parity_label"][pi,aa,5].astype(float)
        ready=v["parity_ready"][pi,aa,5]
        parity_y[(ready<=0)|(ready>=c)|~mature]=np.nan
        first=(oo-t0)//MIN+1
        bound,bridges=rv_floor(x,first,aa,c)
        use=prices&mature&~no_path
        np.testing.assert_allclose(bound[use],orig[use],rtol=1.5e-7,atol=2e-6)
        for ref in ("recent_volatility","ridge","har"):
            base=har.reindex(instances["tree"].index) if ref=="har" else instances[ref].reindex(instances["tree"].index)
            arrays=quantiles(base)
            pair=prices&np.isfinite(arrays).all(1)
            eligible=pair&mature
            seen=eligible&~no_path
            scopes.append(dict(fold=tag,ref=ref,scheduled=len(oo),immature=int((~mature).sum()),
                inactive_grid=int((mature&~anchor.feature_eligible).sum()),
                other_unavailable=int((mature&anchor.feature_eligible&~pair).sum()),
                mature_paired=int(eligible.sum()),native=int(seen.sum()),unresolved=int((eligible&no_path).sum()),
                inactive_definition="frozen active mask; listings/halts cannot be distinguished from absent source history"))
            z=anchor.loc[eligible,["origin","asset","fold","high_vol"]].copy()
            y=orig[eligible]
            w=quantiles(anchor)[eligible]
            r=arrays[eligible]
            floor=bound[eligible]
            score=avg_loss(y,r)-avg_loss(y,w)
            yp=parity_y[eligible]
            z["native"]=score
            z["parity"]=avg_loss(yp,r)-avg_loss(yp,w)
            z["observed"]=np.isfinite(y)
            z["native_rv_floor"]=floor
            z["bridges"]=bridges[eligible]
            z["ref"]=ref
            for key,lo in [("nonnegative",np.zeros(len(floor))),("native_floor",floor)]:
                lower,upper=pin_bounds(r,w,lo)
                z[key+"_low"]=np.where(z.observed,score,lower)
                z[key+"_high"]=np.where(z.observed,score,upper)
            rows.append(z)
    z=pd.concat(rows,ignore_index=True)
    metrics=["native","parity","nonnegative_low","nonnegative_high","native_floor_low","native_floor_high"]
    folds=z.groupby(["ref","fold",z.origin//DAY])[metrics].mean().groupby(["ref","fold"]).mean().reset_index()
    all_=z.groupby(["ref",z.origin//DAY])[metrics].mean().groupby("ref").mean()
    for ref,g in all_.iterrows():
        study="har" if ref=="har" else "ladder"
        rr,arm=("har","tree") if ref=="har" else (("ridge","tree") if ref=="ridge" else ("recent_volatility","tree"))
        for previous,key in [("original","native"),("parity","parity")]:
            np.testing.assert_allclose(g[key],old.loc[(study,rr,arm,"all",previous),"gain"],atol=1e-10)
    write_csv("bounds",all_.reset_index())
    write_csv("bounds-folds",folds)
    write_csv("bounds-coverage",pd.DataFrame(scopes))
    write_csv("bounds-blocks",score_dates(z,["ref"],["native","parity"]))
    pq(z,OUT/"bounds-opportunities.parquet")


def endpoint(t0,x):
    details=[]
    level=np.array([.1,.5,.9])
    for h in (15,60,240):
        for tag,a,b,c in TABLE:
            f=ladder(tag,"endpoint"+str(h))
            arms={arm:z.set_index(["origin","asset"]).sort_index() for arm,z in f.groupby("arm")}
            tab=arms["tree"].reset_index()
            t,coin=tab.origin.to_numpy(),tab.asset.to_numpy()
            start=(t-t0)//MIN+1
            end=start+h
            clock_a=x["available_at"][start,coin]
            clock_b=x["available_at"][end,coin]
            native=(clock_a>0)&(clock_b>0)&(clock_a<c)&(clock_b<c)&(t+(h+1)*MIN<c)&tab.feature_eligible.to_numpy()
            y=np.where(native,1e4*np.log(x["open"][end,coin]/x["open"][start,coin]),np.nan)
            observed=tab.outcome_known.to_numpy()
            assert native[observed].all()
            np.testing.assert_allclose(y[observed],tab.y.to_numpy()[observed],rtol=1e-7,atol=3e-5)
            z=tab.loc[native,["origin","asset","fold","high_vol"]].copy()
            z["native_return"]=y[native]
            z["first_receipt_or_assumption"]=clock_a[native]
            z["terminal_receipt_or_assumption"]=clock_b[native]
            z["complete_path"]=observed[native]
            z["horizon"]=h
            for arm,source in arms.items():
                q=quantiles(source)
                for j in range(3):
                    z[f"{arm}_q{j}"]=q[native,j]
            details.append(z)
    f=pd.concat(details,ignore_index=True)
    pq(f,OUT/"endpoint-opportunities.parquet")
    records=[]; result=[]
    for population,g in [("original",f[f.complete_path]),("new_native_endpoints",f[~f.complete_path]),("union",f)]:
        g=g.copy()
        p=np.column_stack([g[f"tree_q{i}"] for i in range(3)])
        y=g.native_return.to_numpy()
        g["median_gain_vs_zero"]=(abs(y)-abs(y-p[:,1]))*.5
        g["median_gain_vs_vol"]=(abs(y-g.recent_volatility_q1)-abs(y-p[:,1]))*.5
        g["location_gain_vs_zero_centered_tree"]=avg_loss(y,p-p[:,1,None],level)-avg_loss(y,p,level)
        g["joint_gain_vs_recent_volatility"]=avg_loss(y,np.column_stack([g[f"recent_volatility_q{i}"] for i in range(3)]),level)-avg_loss(y,p,level)
        g["accuracy_nonflat"]=np.where(y==0,np.nan,np.where(p[:,1]==0,.5,np.sign(y)==np.sign(p[:,1])))
        g["accuracy_all_signs_exact"]=(np.sign(y)==np.sign(p[:,1])).astype(float)
        metrics=["median_gain_vs_zero","median_gain_vs_vol","location_gain_vs_zero_centered_tree","joint_gain_vs_recent_volatility","accuracy_nonflat","accuracy_all_signs_exact"]
        result.append(score_dates(g,["horizon"],metrics).assign(population=population))
        fresh=g.assign(day=g.origin//DAY,flat=g.native_return.eq(0))
        for scope,hf in [(x,v) for x,v in fresh.groupby(["horizon","fold"])]+[((h,"all"),q) for h,q in fresh.groupby("horizon")]:
            row=dict(horizon=scope[0],fold=scope[1],population=population,rows=len(hf),flat=int(hf.flat.sum()),nonflat=int((~hf.flat).sum()))
            row.update(hf.groupby("day")[metrics].mean().mean().to_dict())
            records.append(row)
    write_csv("endpoints",pd.DataFrame(records))
    write_csv("endpoint-blocks",pd.concat(result,ignore_index=True))


def venue():
    large=pd.read_parquet(PARITY/"venue-opportunities.parquet").set_index(["origin","contract"]).sort_index()
    small=pd.read_parquet(PARITY/"venue-core-matched"/"venue-opportunities.parquet").set_index(["origin","contract"]).sort_index()
    common=large.reindex(small.index)
    assert large.index.is_unique and small.index.is_unique and common.known.equals(small.known)
    np.testing.assert_allclose(common.y,small.y,rtol=0,atol=0,equal_nan=True)
    np.testing.assert_allclose(common.loss_zero,small.loss_zero,rtol=0,atol=1e-10,equal_nan=True)
    frames=[]
    for sample,f in [("four_core_fit",small.assign(high_vol=common.high_vol)),
                     ("four_all_fit",common),("other_ten_all_fit",large.loc[~large.index.isin(small.index)]),
                     ("all_fourteen",large)]:
        f=f.reset_index()
        frames.append(f.assign(sample=sample,tree_gain=f.loss_target_tree-f.loss_zero,har_gain=f.loss_target_har-f.loss_zero,
                               recent_gain=f.loss_vol-f.loss_zero))
    z=pd.concat(frames)
    out=[]
    for sample,g in z.groupby("sample"):
        for reg,b in [("all",g),("high_vol",g[g.high_vol]),("other_vol",g[~g.high_vol])]:
            for v in ("tree_gain","har_gain","recent_gain"):
                e=b[b[v].notna()]
                d=e.groupby(e.origin//DAY)[v].mean()
                out.append(dict(sample=sample,regime=reg,comparison=v,rows=len(e),days=len(d),equal_day=d.mean(),
                                equal_instrument=e.groupby("contract")[v].mean().mean()))
    write_csv("pool-composition",pd.DataFrame(out))


class BoundTests(unittest.TestCase):
    def test_constant_upper_tail_and_joint_knots(self):
        a=np.array([[1.,2.,3.],[2.,4.,8.]])
        b=np.array([[2.,3.,5.],[1.,2.,3.]])
        for f in (0.,2.2,12.):
            floor=np.full(len(a),f)
            low,high=pin_bounds(a,b,floor)
            z=np.array([avg_loss(floor+i,a)-avg_loss(floor+i,b) for i in np.linspace(0,20,40001)])
            np.testing.assert_allclose(low,z.min(0),atol=2e-4)
            np.testing.assert_allclose(high,z.max(0),atol=2e-4)
        l,u=pin_bounds(a,b,np.array([12.,12.]))
        np.testing.assert_allclose(l,u)

    def test_native_bridge_and_cutoff(self):
        price=np.exp(np.arange(60)*.001)*100
        x=dict(open=price[:,None].copy(),close=price[:,None].copy(),available_at=np.arange(1,61)[:,None]*MIN)
        x["available_at"][1:3]=0
        floor,b=rv_floor(x,np.array([0]),np.array([0]),np.array([61*MIN]))
        self.assertAlmostEqual(floor.item(),10*np.sqrt(59))
        self.assertEqual(b.item(),1)
        floor,b=rv_floor(x,np.array([0]),np.array([0]),np.array([60*MIN]))
        self.assertAlmostEqual(floor.item(),10*np.sqrt(58))


if __name__=="__main__":
    r=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(BoundTests))
    if not r.wasSuccessful():
        raise SystemExit(1)
    p=load_panel()
    t0,x,a=replay.tape(p)
    bounds(t0,x,p)
    print("Native bounds and originals reproduced",flush=True)
    endpoint(t0,x)
    print("Native endpoints scored",flush=True)
    venue()
