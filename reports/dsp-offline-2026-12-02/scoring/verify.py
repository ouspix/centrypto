"""Reconcile the scored tape using independent contractions of the probability vectors."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd


def verify(tape, folder):
    p=pd.read_parquet(tape)
    m=pd.to_datetime(p.origin,unit="ms",utc=True)
    p["day"]=m.dt.strftime("%Y-%m-%d")
    labels=["upper","lower","neither","ambiguous"]
    codes=pd.Categorical(p.outcome,categories=labels).codes
    p["known"]=codes>=0
    p["resolved"]=np.isin(codes,[0,1])
    recorded=pd.read_csv(folder/"scores.csv")
    daily=pd.read_csv(folder/"daily.csv")
    neutral=recorded[(recorded.score=="conditional")&(recorded.control=="neutral")&(recorded.scored>0)]
    np.testing.assert_allclose(neutral.control_loss,.25,atol=1e-12,rtol=0)
    maxima=[]
    losses=pd.read_parquet(folder/"observation_losses.parquet")
    for key in ("origin","coin","fold","eligible","outcome","full_hour"):
        np.testing.assert_array_equal(losses[key].to_numpy(),p[key].to_numpy())
    for arm in ("adjusted","prior","neutral"):
        s=p[arm].to_numpy(dtype=float)
        # Brier vector identity 1 - 2 p(observed) + squared norm; no one-hot subtraction.
        joint=np.column_stack([p.hit*s,p.hit*(1.-s),p.neither_p,p.ambiguous_p])
        values=1.-2.*joint[np.arange(len(p)),np.maximum(codes,0)]+(joint**2).sum(axis=1)
        p["four_class_"+arm]=np.where(p.known,values,np.nan)
        p["conditional_"+arm]=np.where(p.resolved,np.where(codes==0,1.-s,s)**2,np.nan)
        for kind in ("four_class","conditional"):
            col=kind+"_"+arm
            np.testing.assert_allclose(p[col],losses[col],atol=2e-15,rtol=0,equal_nan=True)
    for subset,g in (("available",p),("full_hour",p[p.full_hour])):
        for kind in ("four_class","conditional"):
            for challenger,control in (("adjusted","prior"),("adjusted","neutral"),("prior","neutral")):
                delta=g[kind+"_"+control]-g[kind+"_"+challenger]
                day=delta.groupby(g.day).mean()
                row=daily[(daily.subset==subset)&(daily.score==kind)&(daily.challenger==challenger)
                          &(daily.control==control)].set_index("day").gain
                diff=(day-row).abs().max()
                assert diff<1e-10
                maxima.append(diff)
                for key in ("fold","coin"):
                    independent=delta.groupby([g[key],g.day]).mean().groupby(level=0).mean().sort_index()
                    published=recorded[(recorded.group==key)&(recorded.subset==subset)&(recorded.score==kind)
                         &(recorded.challenger==challenger)&(recorded.control==control)].set_index("value").gain
                    np.testing.assert_allclose(independent,published.reindex(independent.index),atol=1e-10,rtol=0)
    op=pd.read_csv(folder/"coverage.csv")
    expected=p.groupby(["day","coin"],observed=True,as_index=False).size().sort_values(["day","coin"])
    op=op.sort_values(["day","coin"])
    merged=expected.merge(op,on=["day","coin"],how="outer",validate="one_to_one",indicator=True)
    assert merged._merge.eq("both").all() and merged.scheduled.eq(merged["size"]).all()
    assert merged.scheduled.eq(288).all() and len(op)==214*14
    assert merged.day.str[:7].eq(merged.fold).all()
    assert op.scheduled.sum()==len(p) and op.eligible.sum()==p.eligible.sum()
    assert op.known_any.sum()==p.known.sum() and op.known_complete.sum()==(p.known & p.full_hour).sum()
    assert op.resolved_any.sum()==p.resolved.sum()
    v=pd.read_csv(folder/"coverage_by_volatility.csv")
    assert v.eligible.sum()==p.eligible.sum() and v.scheduled.sum()==len(p)
    summaries=pd.read_csv(folder/"missing_bounds.csv")
    for r in summaries.itertuples():
        if r.population!="mature_eligible": continue
        # Assign zero membership to ambiguous missing side and choose a legal completion
        # of all unknown four-class labels (neither) to check one interior completion.
        g=p[p.eligible & p.outcome.ne("immature")].copy()
        good=g[r.score+"_"+r.control]-g[r.score+"_"+r.challenger]
        if r.score=="four_class":
            a=g[r.control].to_numpy(float); b=g[r.challenger].to_numpy(float)
            injected=g.hit.to_numpy(float)**2 * ((a**2+(1.-a)**2)-(b**2+(1.-b)**2))
            good=good.fillna(pd.Series(injected,index=g.index))
        mean=good.groupby(g.day).mean().mean()
        assert r.lower-1e-12<=mean<=r.upper+1e-12
    return dict(rows=len(p),instrument_days=len(op),row_level_loss_cells_verified=len(p)*6,
                latest_label_fold=p.fold.max(),
                daily_candidate_pairs_checked=len(maxima),max_abs_published_daily_gain_error=float(max(maxima)),
                sha256=hashlib.sha256(tape.read_bytes()).hexdigest())


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions",type=Path)
    parser.add_argument("output",type=Path)
    a=parser.parse_args()
    result=verify(a.predictions,a.output)
    (a.output/"independent-check.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))
