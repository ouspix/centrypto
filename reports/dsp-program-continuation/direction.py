"""Fixed-tape directional calibration, exact rowwise adverse tipping and coverage."""
from heapq import heappop, heappush
import joblib
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit, logit
from common import (OUT, BASE, DAY, verify_direction, panel, months, stage_mask, pq, equal_day, blocks, attempt)

def affine(p,y,origin):
    x=np.column_stack([np.ones(len(p)),logit(p)])
    _,d=np.unique(origin//DAY,return_inverse=True)
    w=1/np.bincount(d)[d]
    w/=w.sum()
    def loss(b):
        z=x@b
        return float(w@(np.logaddexp(0,z)-y*z)), x.T@(w*(expit(z)-y))
    fit=minimize(loss,[0.,1.],jac=True,method="L-BFGS-B",bounds=[(-1.,1.),(0.,5.)],
                 options={"ftol":1e-12,"gtol":1e-8,"maxls":45})
    if not fit.success:
        raise RuntimeError(fit.message)
    return fit.x

def adverse_steps(known_day, known, unknown_day, unknown):
    """Minimum sum of daily means at each budget of arbitrary added resolved paths.

    Requires at least one known resolved path on every candidate UTC day.
    """
    days=np.unique(known_day)
    if not np.isin(unknown_day,days).all():
        raise ValueError("Tipping calculation needs known day membership")
    candidates=[np.sort(unknown[unknown_day==d]) for d in days]
    sums=np.array([known[known_day==d].sum() for d in days])
    sizes=np.array([(known_day==d).sum() for d in days])
    initial=(sums/sizes).mean()
    q=[]
    def add(i,j):
        if j<len(candidates[i]):
            g=(candidates[i][j]-sums[i]/sizes[i])/(sizes[i]+1)
            if g<0:
                heappush(q,(g,i,j))
    for i in range(len(days)):
        add(i,0)
    gains=[initial]
    while q:
        g,i,j=heappop(q)
        sums[i]+=candidates[i][j]
        sizes[i]+=1
        gains.append(gains[-1]+g/len(days))
        add(i,j+1)
    return np.array(gains)

def run():
    raw=pd.read_parquet(verify_direction())
    hist=pd.read_parquet(BASE/"direction/opportunities.parquet",
        columns=["origin","coin","deadline","prefix_ready","outcome_at_archive_cutoff","signed_5m_bp","signed_15m_bp"])
    p=panel()
    coin=p["coins"]
    raw["prior_cal"]=np.nan
    raw["adjusted_cal"]=np.nan
    details=[]
    for tag,a,b,c in months():
        use=stage_mask(hist.origin,hist.deadline,hist.prefix_ready,a,b)&hist.outcome_at_archive_cutoff.isin(["upper","lower"])
        d=hist.loc[use]
        i=pd.Categorical(d.coin,categories=coin).codes
        f=joblib.load(BASE/f"direction/fit-{tag}.joblib")
        x=d[["signed_5m_bp","signed_15m_bp"]].to_numpy()
        x=np.clip((x-f["mean"][i])/f["sd"][i],-3,3)
        prior=f["prior"][i]
        adjusted=expit(logit(prior)+f["multiplier"]*np.sum(x*f["coeff"],axis=1))
        outer=raw.fold.eq(tag)&raw.eligible
        for arm,pr in [("prior",prior),("adjusted",adjusted)]:
            v=affine(pr,d.outcome_at_archive_cutoff.eq("upper").to_numpy(float),d.origin.to_numpy())
            raw.loc[outer,arm+"_cal"]=expit(v[0]+v[1]*logit(raw.loc[outer,arm]))
            details.append(dict(fold=tag,arm=arm,calibration_rows=len(d),intercept=v[0],slope=v[1]))
    pcols=["prior","adjusted","prior_cal","adjusted_cal"]
    y=raw.outcome.eq("upper")
    known=raw.outcome.isin(["upper","lower"])
    day=raw.origin.to_numpy()//DAY
    daily=[]
    scores=[]
    uncertainty=[]
    tips=[]
    for arm in pcols:
        raw["loss_"+arm]=np.where(known,(raw[arm]-y)**2,np.nan)
    for kind,ref,chal in [("raw","prior","adjusted"),("calibrated","prior_cal","adjusted_cal"),("calibration_prior","prior","prior_cal")]:
        diff=raw["loss_"+ref]-raw["loss_"+chal]
        for pop,m in [("available",known),("complete_hour",known&raw.full_hour)]:
            for fold in ["all",*raw.fold.unique()]:
                sel=m&((raw.fold==fold) if fold!="all" else True)
                ids=raw.origin[sel].to_numpy()
                g=equal_day(ids,diff[sel].to_numpy())
                scores.append(dict(comparison=kind,population=pop,fold=fold,rows=int(sel.sum()),days=len(g),gain=float(g.mean()),
                                   prior_loss=float(equal_day(ids,raw.loc[sel,"loss_"+ref].to_numpy()).mean()),
                                   candidate_loss=float(equal_day(ids,raw.loc[sel,"loss_"+chal].to_numpy()).mean())))
                if fold=="all":
                    daily.extend(dict(comparison=kind,population=pop,day=int(d),gain=v) for d,v in g.items())
                    uncertainty.extend(dict(comparison=kind,population=pop,**v) for v in blocks(
                        g.reindex(np.arange(day.min(),day.max()+1)).to_numpy()))
        if kind=="calibration_prior":
            continue
        low=np.minimum(raw[ref]**2-raw[chal]**2,(1-raw[ref])**2-(1-raw[chal])**2)
        for tag,missing in [("all_mature_unknown",raw.outcome.isin(["gap","missing_entry"])),
                            ("known_entry_only",raw.outcome.eq("gap"))]:
            v=adverse_steps(day[known],diff[known].to_numpy(),day[missing],low[missing].to_numpy())
            hits=np.flatnonzero(v<=0)
            for share in (0.,.0025,.005,.01,.025,.05,.10,.25,1.):
                n=min(int(share*missing.sum()),len(v)-1)
                tips.append(dict(comparison=kind,population=tag,scenario="at_most_fraction",requested=share,
                                 assignments=n,total_admissible=int(missing.sum()),gain=v[n]))
            if len(hits):
                n=int(hits[0])
                tips.append(dict(comparison=kind,population=tag,scenario="first_n_nonpositive",requested=np.nan,
                                 assignments=n,total_admissible=int(missing.sum()),gain=v[n]))
    pq(raw[["origin","coin","fold","outcome","full_hour",*pcols,*["loss_"+a for a in pcols]]],OUT/"direction-diagnostics.parquet")
    for name,rows in [("direction-calibrators",details),("direction-comparison",scores),("direction-daily",daily),
                      ("direction-blocks",uncertainty),("direction-tipping",tips)]:
        pd.DataFrame(rows).to_csv(OUT/(name+".csv"),index=False)

if __name__=="__main__":
    with attempt("DIRECTION"):
        run()
