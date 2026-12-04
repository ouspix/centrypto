"""Exposed-date diagnostics and a field-clock census for the frozen market hypotheses."""
import json
import sys
import numpy as np
import pandas as pd
import pyarrow.parquet as pp

from rules import HERE,CFG,COINS,BAR,SLOT,DAY
sys.path.insert(0,str(HERE.parent/"dsp-native-audit"))
from audit_common import OUT as AUDIT,RT,PREV,MIN,CUT,TABLE,pq,sha,replay
from common import blocks
from history import load_panel
from dsp_frontends import rolling

DEST=RT/"conditional-intelligence"
DEST.mkdir(exist_ok=True,parents=True)


def period():
    p=load_panel()
    values=np.load(PREV/"values.npy",mmap_mode="r")
    masks=np.load(PREV/"observed.npy",mmap_mode="r")
    ages=np.load(PREV/"ages.npy",mmap_mode="r")
    assert [coin.split(":")[-1] for coin in p["coins"]]==COINS
    return p,values,masks,ages


def census(p,v,m,age):
    actual=pd.to_datetime(p["origin"],unit="ms",utc=True)
    use=(actual>=pd.Timestamp("2026-05-01",tz="UTC"))&(actual<pd.Timestamp("2026-12-01",tz="UTC"))
    active=p["active"][use]
    fields=[(0,"native return"),(5,"volume"),(8,"recorded taker buy imbalance"),(9,"trade count"),
            (12,"open interest"),(13,"mark-index basis"),(14,"settled funding"),
            (27,"book spread"),(28,"top depth"),(29,"top imbalance"),(32,"peer return")]
    rows=[]
    for i,name in fields:
        val=v[use,:,i]
        ms=m[use,:,i]&active
        supplied=val[ms]
        ages=age[use,:,i][ms]
        rows.append(dict(field=name,active=int(active.sum()),supplied=len(supplied),coverage=ms.sum()/active.sum(),
                        nonzero=int(np.count_nonzero(supplied)),distinct=len(np.unique(supplied)),
                        age_p95_minutes=float(np.quantile(ages,.95)) if len(ages) else None))
    rows.append(dict(field="liquidation activity",active=int(active.sum()),supplied=0,coverage=0,nonzero=0,distinct=0))
    pd.DataFrame(rows).to_csv(DEST/"historical-field-clock-census.csv",index=False)
    return rows


def frame(p,values,masks):
    t=p["origin"]
    r=values[:,:,0]*10000.
    ok=masks[:,:,0]
    energies=[np.maximum(CFG["volatility_rms_floor_bps"]**2,
              rolling(np.where(ok,r*r,0),n)/np.maximum(rolling(ok,n),1)) for n in CFG["windows"]]
    fast,mid,slow=energies
    support=(rolling(ok,72)>=np.ceil(.9*72))&(rolling(ok,12)==12)&p["active"]
    simple=fast/slow>=CFG["state_fast_slow"]
    multi=simple&(fast/mid>=CFG["state_fast_medium"])&(mid/slow>=CFG["state_medium_slow"])
    drift=rolling(np.where(ok,r,0),3)
    present=((t%SLOT)==0)&(t>=TABLE[0][2])&(t<TABLE[-1][3])
    receipt=json.loads((HERE.parent/"dsp-native-audit/ARTIFACTS.json").read_text())["members"]
    path=AUDIT/"endpoint-opportunities.parquet"
    root=HERE.parents[1]
    expected=receipt[str(path.relative_to(root))]["sha256"]
    assert sha(path)==expected
    native=pd.read_parquet(path,columns=["origin","asset","horizon","native_return","fold"],filters=[("horizon","==",15)])
    i,j=np.where(support&present[:,None])
    d=pd.DataFrame(dict(origin=t[i],asset=j,idx=i,simple=simple[i,j],multiscale=multi[i,j],
                        current=r[i,j],drift=drift[i,j],recent_ratio=(fast/slow)[i,j],
                        sign_flow=values[i,j,8],flow_valid=masks[i,j,8],
                        count=np.expm1(values[i,j,9]),count_valid=masks[i,j,9],
                        notional=np.expm1(values[i,j,6]),notional_valid=masks[i,j,6],
                        recent_book=masks[i,j,27],spread_bps=values[i,j,27]))
    left,right=[COINS.index(c) for c in CFG["leaders"]]
    a=r[i-1,left]; b=r[i-1,right]
    average=(a+b)/2
    side=np.sign(average)
    follower=~np.isin(j,[left,right])
    lead=ok[i-1,left]&ok[i-1,right]&(a*b>0)&follower&(abs(average)>=CFG["leader_abs_bps"])
    lead&=(d.current.to_numpy()*side<CFG["follower_already_moved_fraction"]*abs(average))
    leader=d.loc[lead].assign(hypothesis="leadership",side=side[lead],strength=abs(average[lead])/(1+abs(d.current.to_numpy()[lead])))
    flow=d.flow_valid&d.count_valid&d.notional_valid&d.sign_flow.abs().ge(CFG["flow_abs_ratio"])&d["count"].ge(CFG["flow_min_trades"])&d.notional.ge(CFG["flow_min_notional_usdc"])
    fl=d.loc[flow].assign(hypothesis="flow_proxy",side=np.sign(d.loc[flow,"sign_flow"]),
                          strength=d.loc[flow,"sign_flow"].abs()*np.sqrt(np.log1p(d.loc[flow,"notional"])))
    join=pd.concat([leader,fl],ignore_index=True)
    join=(join.sort_values(["hypothesis","origin","strength","asset"],ascending=[1,1,0,1])
         .drop_duplicates(["hypothesis","origin"]).merge(native,on=["origin","asset"],how="left",validate="many_to_one"))
    join["fold"]=pd.to_datetime(join.origin,unit="ms",utc=True).dt.strftime("%Y-%m")
    cut=join.fold.map(CUT)
    join=join[join.origin+16*MIN<cut].copy()
    join["day"]=join.origin//DAY
    join["gross_aligned"]=(np.expm1(join.native_return/10000)*join.side)*10000
    join["cost_proxy_net"]=join.gross_aligned-14
    i,j=join.idx.to_numpy(),join.asset.to_numpy()
    u=(i-12).clip(0)
    oi=masks[i,j,12]&masks[u,j,12]
    join["archived_oi_log_usd_change"]=np.where(oi,values[i,j,12]-values[u,j,12],np.nan)
    join["archived_settled_funding"]=np.where(masks[i,j,14],values[i,j,14],np.nan)
    join["medium_energy"],join["slow_energy"]=mid[i,j],slow[i,j]
    for k in range(3):
        start=i-3*(k+1)
        ix=start[:,None]+np.arange(3)
        seen=ok[ix,j[:,None]].all(1)&(start>=0)
        join[f"older_block_{k}"]=np.where(seen,(r[ix,j[:,None]]**2).mean(1),np.nan)
    t0,x,a=replay.tape(p)
    start=(join.origin.to_numpy()-t0)//MIN+1
    j=join.asset.to_numpy()
    step=start[:,None]+np.arange(16)
    clock=x["available_at"][step,j[:,None]]
    full=(clock>0).all(1)&(clock<cut.loc[join.index].to_numpy()[:,None]).all(1)
    open_=x["open"][step,j[:,None]]
    with np.errstate(divide="ignore",invalid="ignore"):
        move=1e4*np.diff(np.log(open_),axis=1)
    net=move.sum(1)
    summed=abs(move).sum(1)
    eff=abs(net)/np.maximum(summed,1e-12)
    complete=full&join.native_return.notna().to_numpy()
    np.testing.assert_allclose(net[complete],join.native_return.to_numpy()[complete],atol=2e-6,rtol=1e-7)
    aligned=net*join.side.to_numpy()
    minimum=CFG["directional_min_bps"]
    regime=np.select([(aligned>=minimum)&(eff>=CFG["expansion_efficiency"]),
                      (aligned<=-minimum)&(eff>=CFG["expansion_efficiency"]),
                      (summed>=minimum)&(eff<=CFG["chop_efficiency"])],
                     ["aligned_expansion","opposed_expansion","chop"],default="other")
    join["path_regime"]=np.where(complete,regime,None)
    return join


def assess(join):
    metrics=[]; diffs=[]; path_rows=[]
    for name,f in join.groupby("hypothesis"):
        for cell,g in [("none",f[~f.simple]),("simple_only",f[f.simple&~f.multiscale]),("multiscale",f[f.multiscale]),
                       ("aligned_drift",f[f.drift*f.side>0]),("opposed_drift",f[f.drift*f.side<=0]),
                       ("archived_narrow_book",f[f.recent_book&f.spread_bps.le(CFG["decision_max_spread_bps"])])]:
            available=g[g.native_return.notna()].copy()
            if not len(available):
                continue
            available["sign_success"]=available.gross_aligned.gt(0)
            available["large_move"]=available.native_return.abs().ge(CFG["directional_min_bps"])
            d=available.groupby("day")[["gross_aligned","cost_proxy_net","sign_success","large_move"]].mean()
            metrics.append(dict(hypothesis=name,cell=cell,signals=len(g),native=int(len(available)),days=len(d),**d.mean().to_dict()))
        f=f.assign(energy=np.select([f.multiscale,f.simple],["multi","single"],default="none"),
                   drift_side=np.where(f.drift*f.side>0,"aligned","opposed_or_flat"))
        targets=[("energy","energy",f),
                 ("energy_and_drift",["energy","drift_side"],f)]
        b=f[f.recent_book].assign(spread_flag=lambda x:np.where(x.spread_bps.le(4),"narrow","other"))
        i=f[f.archived_oi_log_usd_change.notna()].assign(oi_flag=lambda x:np.where(x.archived_oi_log_usd_change.le(-.01),"declining","other"))
        a=f[f.archived_settled_funding.notna()].assign(funding_flag=lambda x:np.where(x.archived_settled_funding*x.side>=.0001,"crowded","other"))
        targets += [("energy_and_spread",["energy","spread_flag"],b),
                    ("energy_and_oi_usd_proxy",["energy","oi_flag"],i),
                    ("energy_and_past_settled_funding",["energy","funding_flag"],a)]
        for label,columns,top in targets:
            for grp,g in top.groupby(columns):
                desc="/".join(grp) if isinstance(grp,tuple) else grp
                k=g[g.path_regime.notna()].copy()
                kinds=("aligned_expansion","opposed_expansion","chop")
                counts={x:int(k.path_regime.eq(x).sum()) for x in kinds}
                path_rows.append(dict(hypothesis=name,slice=label,cell=desc,scheduled=len(g),native_paths=len(k),
                                      days=k.day.nunique(),**counts))
        v=f.copy()
        differ=v.simple.ne(v.multiscale)
        v["difference"]=np.where(differ,-v.cost_proxy_net,0)
        known=v[v.difference.notna()]
        daily=known.groupby("day").difference.mean()
        common=dict(hypothesis=name,signals=len(v),changed=int(differ.sum()),unknown_changed=int((differ&v.cost_proxy_net.isna()).sum()),
                    known_days=len(daily),net_gain_bps_per_known_signal=daily.mean())
        diffs.extend(dict(common,**e) for e in blocks(daily.reindex(range(int(daily.index.min()),int(daily.index.max()+1))).to_numpy()))
    pd.DataFrame(metrics).to_csv(DEST/"historical-condition-cells.csv",index=False)
    pd.DataFrame(diffs).to_csv(DEST/"historical-policy-differences.csv",index=False)
    pd.DataFrame(path_rows).to_csv(DEST/"historical-path-interactions.csv",index=False)
    pq(join,DEST/"historical-opportunities.parquet")


if __name__=="__main__":
    p,v,m,a=period()
    census(p,v,m,a)
    assess(frame(p,v,m))
