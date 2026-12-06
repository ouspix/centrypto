"""Score causal April gates and fixed-volume controls on frozen movement warnings."""
import argparse
import numpy as np
import pandas as pd

from inputs import ARMS, CORRECTION, DAY, KEY, LEADS, OUT, STAGES, corrected, revised_catalog, one, audit
from lead import BANDS, INTERVALS, native_truth, grade
from predict import QUANTILES, clock_hash
from study_common import label_alerts

OUTCOMES = ("correct","empty","too_soon","wrong_coin","wrong_side","unresolved")
STYLE = {"network":"network","incumbent":"incumbent","joint_tree":"joint_tree","network_action":"network"}
BOOTSTRAPS = 4000


def restricted_cases(gate, g, q, thresholds):
    if q==100:
        return np.ones(len(g),dtype=bool)
    return g.confidence.to_numpy()>=thresholds.loc[(gate,q)]


def masks(g, thresholds):
    for (arm,gate),k in g.groupby(["arm","gate"],sort=False):
        actual = g[g.arm.eq(gate)].set_index("origin").confidence.reindex(k.origin).to_numpy()
        gate_rank = k.assign(confidence=actual)
        hashes = k.origin.map(clock_hash).to_numpy()
        for q in (*QUANTILES,100):
            select = restricted_cases(gate,gate_rank,q,thresholds)
            yield arm,"score" if q!=100 else "forced",q,k,select
            if arm not in STYLE or q==100:
                continue
            yield arm,"hash",q,k,hashes>=thresholds.loc[("hash",q)]
            elapsed = np.zeros(len(k),dtype=bool)
            stages = k.stage.to_numpy()
            for stage in STAGES:
                ids = np.flatnonzero(stages==stage)
                n = int(select[ids].sum())
                by_hash = ids[np.argsort(-hashes[ids],kind="stable")]
                elapsed[by_hash[:n]] = True
            yield arm,"matched_hash",q,k,elapsed


def rate(n,d):
    return 100*n/d if d else np.nan


def totals(g, use):
    x=g[use]
    n=len(x)
    r=dict(scheduled=len(g),issued=n,issued_pct=rate(n,len(g)))
    r.update({name:int(x.outcome.eq(name).sum()) for name in OUTCOMES})
    for name in INTERVALS:
        h=x[f"hit_{name}"]
        lo=int(h.sum())
        hi=int(x[f"could_{name}"].sum())
        r.update({f"{name}_{metric}":val for metric,val in dict(
            lower=lo,upper=hi,precision_lower=rate(lo,n),precision_upper=rate(hi,n),
            retained_lower=rate(lo,len(g)),retained_upper=rate(hi,len(g)),
            forced=int(g[f"hit_{name}"].sum()),suppressed=int(g[f"hit_{name}"].sum())-lo,
            distinct=x.loc[h,"episode"].nunique()).items()})
    return r


def uncertainty(a,b,n,scope):
    first=a.sort_values("origin")
    other=b.sort_values("origin")
    np.testing.assert_array_equal(first.origin,other.origin)
    aa=first.issued.to_numpy(dtype=bool)
    ab=other.issued.to_numpy(dtype=bool)
    ha=first[f"hit_{n}"].to_numpy(dtype=bool)&aa
    hb=other[f"hit_{n}"].to_numpy(dtype=bool)&ab
    pa=first[f"could_{n}"].to_numpy(dtype=bool)&aa
    pb=other[f"could_{n}"].to_numpy(dtype=bool)&ab
    same=aa&ab&(first.asset.to_numpy()==other.asset.to_numpy())&(first.pred_side.to_numpy()==other.pred_side.to_numpy())
    lower=np.where(same,0,ha.astype(int)-pb).sum()
    upper=np.where(same,0,pa.astype(int)-hb).sum()
    days=first.origin.to_numpy()//DAY
    start,stop=int(days.min()),int(days.max())+1
    x=np.column_stack([np.bincount(days-start,weights=v,minlength=stop-start)
                       for v in (ha,hb,aa,ab,np.ones(len(days)))])
    rng=np.random.default_rng(20261206)
    size=len(x)
    starts=rng.integers(size,size=(BOOTSTRAPS,int(np.ceil(size/7))))
    indexes=((starts[:,:,None]+np.arange(7))%size).reshape(BOOTSTRAPS,-1)[:,:size]
    ma,mb,ia,ib,ds=x[indexes].sum(axis=1).T
    valid=(ia>0)&(ib>0)
    survived=100*(ma-mb)/ds
    precision=100*(ma[valid]/ia[valid]-mb[valid]/ib[valid])
    qlo,qhi=np.quantile(survived,[.025,.975])
    plo,phi=np.quantile(precision,[.025,.975]) if len(precision) else (np.nan,np.nan)
    denom_a,denom_b=aa.sum(),ab.sum()
    # For equal predictions, use their shared truth once even when the precision denominators differ.
    weights=np.where(same,1/max(1,denom_a)-1/max(1,denom_b),0)
    pl=rate(ha[~same].sum(),denom_a)-rate(pb[~same].sum(),denom_b)
    pu=rate(pa[~same].sum(),denom_a)-rate(hb[~same].sum(),denom_b)
    if denom_a and denom_b:
        pl+=100*np.minimum(weights*ha,weights*pa)[same].sum()
        pu+=100*np.maximum(weights*ha,weights*pa)[same].sum()
    return dict(scope=scope,lead=n,scheduled=len(a),a_issued=int(denom_a),b_issued=int(denom_b),
        a_hits=int(ha.sum()),b_hits=int(hb.sum()),gain=int(ha.sum()-hb.sum()),bound_lo=int(lower),bound_hi=int(upper),
        per_100_scheduled=rate(ha.sum()-hb.sum(),len(a)),scheduled_boot_lo=qlo,scheduled_boot_hi=qhi,
        precision_gain=rate(ha.sum(),denom_a)-rate(hb.sum(),denom_b),precision_bound_lo=pl,precision_bound_hi=pu,
        precision_boot_lo=plo,precision_boot_hi=phi)


def reliability(g,tag,scope,rows,brier):
    for arm,k in g[g.arm.isin(STYLE)].groupby("arm"):
        p=k.confidence.to_numpy()
        good=k.hit_60.to_numpy()
        possible=k.could_60.to_numpy()
        known=good|~possible
        e0=p*p
        e1=(1-p)**2
        fixed=np.where(good,e1,e0)
        low=np.where(known,fixed,np.minimum(e0,e1))
        high=np.where(known,fixed,np.maximum(e0,e1))
        brier.append(dict(panel=tag,scope=scope,arm=arm,clocks=len(k),identified=int(known.sum()),
                          known_only_brier=fixed[known].mean(),brier_lower=low.mean(),brier_upper=high.mean(),
                          mean_confidence=p.mean(),win_lower=good.mean(),win_upper=possible.mean()))
        for i in range(10):
            use=(p>=i/10)&((p<(i+1)/10) if i<9 else (p<=1))
            if use.any():
                den=int(use.sum())
                rows.append(dict(panel=tag,scope=scope,arm=arm,bin_lower=i/10,bin_upper=(i+1)/10,clocks=den,
                     predicted=p[use].mean(),identified=int((known&use).sum()),joint_correct=int((good&use).sum()),
                     joint_possible=int((possible&use).sum()),empty=int(k.loc[use,"outcome"].eq("empty").sum()),
                     too_soon=int(k.loc[use,"outcome"].eq("too_soon").sum()),
                     rate_lower=(good&use).sum()/den,rate_upper=(possible&use).sum()/den,
                     identified_rate=(good&use).sum()/max(1,(known&use).sum())))


def benchmark(g):
    old=pd.read_parquet(CORRECTION/"frozen-alert-replay.parquet")
    rename={"network":"network","incumbent":"frozen_side_tree","joint_tree":"joint_tree"}
    for arm, original in rename.items():
        a=g[g.arm.eq(arm)].sort_values("origin")
        b=old[old.arm.eq(original)].sort_values("origin")
        assert len(a)==5098
        np.testing.assert_array_equal(a[KEY].to_numpy(),b[KEY].to_numpy())
        np.testing.assert_array_equal(a.pred_side,b.pred_up)
        np.testing.assert_array_equal(a.hit_60,b.joint_hit)
        np.testing.assert_array_equal(a.p_coin,b.coin_score)
        np.testing.assert_array_equal(a.p_up,b.p_up)
    totals=g[g.arm.isin(ARMS)].groupby("arm").hit_60.sum().to_dict()
    assert totals=={"network":484,"incumbent":424,"joint_tree":450},totals
    r=pd.read_csv(CORRECTION/"target-alerts.csv")
    assert len(r)==3037 and r.origin.is_unique
    network=g[g.arm.eq("network")].merge(r[["origin","network_verdict","lead_ms"]],on="origin",validate="one_to_one")
    assert network.hit_60.eq(network.network_verdict.eq("verified_correct")).all()
    counts=[]
    for name,(lo,hi) in BANDS.items():
        expected=int((network.hit_60 & network.lead_ms.ge(lo*1000)&network.lead_ms.lt(hi*1000)).sum())
        assert expected==int(network[f"hit_{name}"].sum())
        counts.append(expected)
    assert counts==[64,29,74],counts
    print(f"Matched 5,098 score bits and calls per arm. Correct hits {totals}. Recovery lead bands {counts}.",flush=True)


def period_parts(k):
    yield "all",k,np.ones(len(k),dtype=bool)
    for stage in STAGES:
        q=k.stage.eq(stage).to_numpy()
        yield stage,k[q],q


def main(tag):
    source="transfer-graded-eligibility.parquet" if tag=="transfer" else "outer-eligibility.parquet"
    f=pd.read_parquet(OUT/source)
    d=pd.read_parquet(OUT/f"{tag}-calls.parquet")
    ref=corrected()
    if tag=="transfer":
        ref=revised_catalog(ref,pd.read_parquet(OUT/"transfer-recovery.parquet"))
    c,t=native_truth(f,ref)
    g=grade(d,c,t)
    if tag=="outer":
        benchmark(g)
    g.to_parquet(OUT/f"{tag}-clock-ledger.parquet",index=False,compression="zstd")
    truth=c.merge(f[["origin","stage"]].drop_duplicates(),on="origin",validate="one_to_one")
    evidence=[]
    for scope,p,_ in period_parts(truth):
        evidence.append(dict(scope=scope,clocks=len(p),known_winner=int(p.winner.between(0,13).sum()),
            known_winner_and_side=int((p.winner.between(0,13)&p.side.ge(0)).sum()),
            exact_winner=int((p.winner.between(0,13)&p.lead_lo_ms.eq(p.lead_hi_ms)).sum()),
            interval_winner=int((p.winner.between(0,13)&p.lead_lo_ms.ne(p.lead_hi_ms)).sum()),
            verified_empty=int(p["empty"].sum()),proved_too_soon=int(p.short.sum()),unresolved=int(p.winner.lt(0).sum())))
    pd.DataFrame(evidence).to_csv(OUT/f"{tag}-clock-coverage.csv",index=False)
    threshold=pd.read_csv(OUT/"thresholds.csv",float_precision="round_trip").set_index(["arm","target"]).cutoff
    stats=[]
    assets=[]
    choices={}
    direction=[]
    to_save=[]
    for arm,policy,q,k,issued in masks(g,threshold):
        choices[arm,policy,q]=k.assign(issued=issued)
        to_save.append(k[KEY+["arm","stage"]].assign(policy=policy,target=q,issued=issued))
        for scope,p,scope_mask in period_parts(k):
            use=issued[scope_mask]
            stats.append(dict(scope=scope,arm=arm,policy=policy,target=q,**totals(p,use)))
            if scope in STAGES and policy in ("score","forced"):
                k0=p.assign(issued=use)
                directional=k0[k0.issued & k0.winner.eq(k0.asset) & k0.side.ge(0)]
                direction.append(dict(scope=scope,arm=arm,target=q,eligible=len(directional),
                                      side_correct=int(directional.hit_60.sum())))
                for asset in range(14):
                    sub=k0[k0.asset.eq(asset)]
                    assets.append(dict(scope=scope,arm=arm,policy=policy,target=q,asset=asset,
                         scheduled_clocks=len(p),choices=len(sub),**totals(sub,sub.issued.to_numpy())))
    pd.concat(to_save,ignore_index=True).to_parquet(OUT/f"{tag}-issuance.parquet",index=False,compression="zstd")
    compare=[]
    for lead in LEADS:
        for q in (25,50,75,100):
            model_policy="forced" if q==100 else "score"
            pairs=[("network",model_policy,m,model_policy) for m in ("incumbent","joint_tree","network_action",
                   "network_coin_only","network_with_tree_side")]
            pairs += [("joint_tree",model_policy,m,model_policy) for m in ("joint_tree_coin_only","joint_tree_with_network_side")]
            if q<100:
                pairs += [(m,"score",m,p) for m in STYLE for p in ("hash","matched_hash")]
            for a,policy_a,b,policy_b in pairs:
                g1,g2=choices[a,policy_a,q],choices[b,policy_b,q]
                for scope,p,_ in period_parts(g1):
                    r=g2 if scope=="all" else g2[g2.stage.eq(scope)]
                    compare.append(dict(a=a,b=b,policy_a=policy_a,policy_b=policy_b,target=q,
                                        **uncertainty(p,r,lead,scope)))
    rel=[]
    br=[]
    for scope,p,_ in period_parts(g):
        reliability(p,tag,scope,rel,br)
    if tag=="outer":
        reliability(pd.read_parquet(OUT/"april-ledger.parquet"),"april","tune",rel,br)
    for name,data in (("scorecard",stats),("paired",compare),("per-contract",assets),("directions",direction),
                      ("reliability",rel),("brier",br)):
        pd.DataFrame(data).to_csv(OUT/f"{tag}-{name}.csv",index=False)
    panel,*_=one.panel_and_labels()
    a=g[g.arm.eq("incumbent")][KEY+["stage"]].reset_index(drop=True)
    broad=pd.concat([p.join(audit(p,ref[ref.stage.eq(stage)],panel,stage)) for stage,p in a.groupby("stage")])
    broad_results=[]
    for scope,p,_ in period_parts(broad):
        for q in (25,50,75,100):
            ids=choices["incumbent","score" if q<100 else "forced",q].query("issued").origin
            subset=label_alerts(p[p.origin.isin(ids)])
            broad_results.append(dict(scope=scope,target=q,scheduled=len(p),issued=len(subset),
                distinct_catches=int(subset.status.eq("catch").sum()),certified=int(subset.certified_lower.sum()),
                verified_no_crossing=int(subset.status.eq("no_crossing").sum())))
    pd.DataFrame(broad_results).to_csv(OUT/f"{tag}-incumbent-either-direction.csv",index=False)
    print(tag,"scored",len(c),"decision clocks",flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("panel",choices=["outer","transfer"])
    main(p.parse_args().panel)
