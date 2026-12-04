"""Chronological prior-versus-frozen-sign calibration on native 15-minute endpoints."""
import numpy as np
import pandas as pd
import joblib
from scipy.special import expit,logit
from scipy.optimize import minimize

from desk_common import OUT,PREV,TABLE,DAY,MIN,RT,csv,pq,replay,accepted,score_dates
from cheap import setup,flat_design,CORE


def native_endpoints(p):
    t0,x,a=replay.tape(p)
    first=(p["origin"]-t0)//MIN+1
    end=first+15
    a=x["open"][first]
    b=x["open"][end]
    u=x["available_at"][first]
    v=x["available_at"][end]
    with np.errstate(divide="ignore",invalid="ignore"):
        y=1e4*np.log(b/a)
    known=(u>0)&(v>0)&np.isfinite(y)&p["active"]
    return np.where(known,y,np.nan),np.where(known,np.maximum(u,v),0)


def calibrate(d,prior,use_signal):
    y=d.native_return.gt(0).to_numpy(dtype=float)
    cols=[np.ones(len(d)),logit(prior[d.asset])]
    if use_signal:
        cols.append(np.sign(d.tree_q1.to_numpy()))
    x=np.column_stack(cols)
    _,g,num=np.unique(d.origin.to_numpy()//DAY,return_inverse=True,return_counts=True)
    weight=(1/num[g])/len(num)
    ref=np.zeros(x.shape[1])
    ref[1]=1.
    def objective(beta):
        z=x@beta
        u=beta-ref
        loss=weight@(np.logaddexp(0,z)-y*z)+.001*(u@u)
        gradient=x.T@(weight*(expit(z)-y))+.002*u
        return loss,gradient
    opt=minimize(objective,ref,jac=True,method="L-BFGS-B",options=dict(ftol=1e-14,gtol=1e-9))
    assert opt.success or np.linalg.norm(opt.jac)<1e-6
    return opt.x


def april(p,origins,assets,d,y,t):
    _,a,b,c=TABLE[0]
    use=np.flatnonzero(p["active"].ravel()&(origins>=a)&(origins+16*MIN<b)&(t.ravel()>0)&(t.ravel()<b))
    vol=p["vol"].ravel()
    depths=joblib.load(PREV/"ladder"/"2026-05-endpoint15.joblib")[3]
    x=flat_design(d,use,assets,vol,CORE,CORE)
    p0=np.sort(np.column_stack([r.predict(x) for r in depths]),axis=1)*vol[use,None]*np.sqrt(16/5)
    return pd.DataFrame(dict(origin=origins[use],asset=assets[use],native_return=y.ravel()[use],
                             tree_q1=p0[:,1],terminal_available=t.ravel()[use]))


def main():
    p,o,assets,d,targets,ready=setup()
    y,t=native_endpoints(p)
    committed=pd.read_parquet(accepted("endpoint-opportunities.parquet"),filters=[("horizon","==",15)])
    dd=april(p,o,assets,d,y,t)
    pq(dd,OUT/"sign15-april-out-of-fit.parquet")
    curves=[]
    details=[]
    for i,(tag,cal_start,eval_start,eval_end) in enumerate(TABLE):
        # The prior is earlier than the calibration sample and remains fixed through the fold.
        cutoff=cal_start
        mature=(t>0)&(t<cutoff)&(p["origin"][:,None]+16*MIN<cutoff)
        nc=(mature&(y!=0)).sum(axis=0)
        up=(mature&(y>0)).sum(axis=0)
        prior=(up+2)/(nc+4)
        src=dd if i==0 else committed[committed.fold.eq(TABLE[i-1][0])]
        sel=(src.origin>=cal_start)&(src.origin+16*MIN<eval_start)&src.native_return.ne(0)
        cal=src.loc[sel].copy()
        assert len(cal)>1000 and cal.origin.max()<eval_start
        coef=[calibrate(cal,prior,False),calibrate(cal,prior,True)]
        test=committed.loc[committed.fold.eq(tag)].copy()
        logp=logit(prior[test.asset])
        test["raw_prior"]=prior[test.asset]
        test["prior"]=expit(coef[0][0]+coef[0][1]*logp)
        test["prior_sign"]=expit(coef[1][0]+coef[1][1]*logp+coef[1][2]*np.sign(test.tree_q1))
        test["observed_up"]=np.where(test.native_return.ne(0),test.native_return.gt(0),np.nan)
        for arm in ("raw_prior","prior","prior_sign"):
            test[arm+"_loss"]=(test[arm]-test.observed_up)**2
        test["gain"]=test.prior_loss-test.prior_sign_loss
        test=pd.DataFrame(test[["origin","asset","fold","native_return","complete_path","tree_q0","tree_q1","tree_q2",
                              "raw_prior","prior","prior_sign","raw_prior_loss","prior_loss","prior_sign_loss","gain","observed_up"]])
        curves.append(test)
        for key in range(len(nc)):
            details.append(dict(fold=tag,asset=key,calibration_rows=len(cal),asset_calibration_rows=int(cal.asset.eq(key).sum()),
                prior_fitting_cutoff=int(cutoff),latest_out_of_fold_origin=int(cal.origin.max()),prior_n=int(nc[key]),
                prior_up=int(up[key]),prior=prior[key],prior_intercept=coef[0][0],prior_slope=coef[0][1],
                plus_intercept=coef[1][0],plus_slope=coef[1][1],sign_coefficient=coef[1][2]))
    csv("sign15-fit",pd.DataFrame(details))
    f=pd.concat(curves,ignore_index=True)
    pq(f,OUT/"sign15-opportunities.parquet")
    summaries=[]; bins=[]; ci=[]
    for cohort,z in [("all",f),("complete",f[f.complete_path]),("new_endpoint",f[~f.complete_path])]:
        z=z.copy()
        z["day"]=z.origin//DAY
        ci.append(score_dates(z.assign(cohort=cohort),["cohort"],["gain"]))
        for tag,g in [("all",z),*list(z.groupby("fold"))]:
            moved=g[g.native_return.ne(0)].copy()
            sign=np.sign(moved.native_return)
            rec=dict(cohort=cohort,scope=tag,rows=len(g),nonflat=len(moved),flat=len(g)-len(moved),
                     up=int((sign>0).sum()),down=int((sign<0).sum()),equal_day_up=moved.groupby("day").observed_up.mean().mean())
            for arm in ("raw_prior","prior","prior_sign","raw_median"):
                pred=np.sign(moved.tree_q1) if arm=="raw_median" else np.sign(moved[arm]-.5)
                hit=pred==sign
                informative=pred!=0
                acc=np.where(informative,hit,.5)
                rec[arm+"_acc"]=pd.Series(acc).groupby(moved.day.to_numpy()).mean().mean()
                rec[arm+"_ties"]=int((~informative).sum())
                rec[arm+"_mean_abs_correct"]=abs(moved.native_return[informative&hit]).mean()
                rec[arm+"_mean_abs_incorrect"]=abs(moved.native_return[informative&~hit]).mean()
                if arm!="raw_median":
                    rec[arm+"_brier"]=moved.groupby("day")[arm+"_loss"].mean().mean()
                    rec[arm+"_forecast_up"]=moved.groupby("day")[arm].mean().mean()
                    b=pd.cut(moved[arm],[-.001,.4,.45,.48,.5,.52,.55,.6,1.001])
                    for label,h in moved.assign(bin=b).groupby("bin",observed=True):
                        d=h.groupby("day")[[arm,"observed_up"]].mean()
                        bins.append(dict(cohort=cohort,scope=tag,arm=arm,bin=str(label),n=len(h),days=len(d),
                                         predicted=d[arm].mean(),observed=d.observed_up.mean()))
            rec["brier_gain"]=moved.groupby("day").gain.mean().mean()
            summaries.append(rec)
    csv("sign15-results",pd.DataFrame(summaries))
    csv("sign15-calibration",pd.DataFrame(bins))
    csv("sign15-blocks",pd.concat(ci))
    nonflat=f[f.native_return.ne(0)].copy()
    signed=np.sign(nonflat.native_return)
    for arm in ("prior","prior_sign","raw_prior","raw_median"):
        c=np.sign(nonflat[arm]-.5) if arm!="raw_median" else np.sign(nonflat.tree_q1)
        nonflat[arm+"_choice"]=c
        nonflat[arm+"_correct"]=np.where(c==0,.5,c==signed)
    nonflat["accuracy_gain"]=nonflat.prior_sign_correct-nonflat.prior_correct
    nonflat["richer_vs_raw_prior_accuracy"]=nonflat.prior_sign_correct-nonflat.raw_prior_correct
    nonflat["changed_call"]=(nonflat.prior_sign_choice!=nonflat.prior_choice).astype(float)
    csv("sign15-accuracy-blocks",score_dates(nonflat.assign(sample="native_union"),["sample"],
               ["accuracy_gain","richer_vs_raw_prior_accuracy","changed_call"]))


if __name__=="__main__":
    main()
