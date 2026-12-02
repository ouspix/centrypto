"""Historical, descriptive, paired Brier comparison. Invoke after the study seal."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit
from bounds import bounds_per_day, calendar_bounds

DAY = 86_400_000
ARMS = ("neutral","prior","adjusted")
PAIRS = (("adjusted","prior"),("adjusted","neutral"),("prior","neutral"))
TYPES = ("conditional","four_class")
LABELS = ("upper","lower","neither","ambiguous","missing_entry","gap","immature","ineligible")
EDGES = np.arange(11)/10.


def validate(df, strict=True):
    for column in ("eligible","full_hour"):
        if df[column].isna().any() or not pd.api.types.is_bool_dtype(df[column].dtype):
            raise ValueError(f"{column} must be a complete boolean field")
    if df.duplicated(["origin","coin"]).any():
        raise ValueError("Duplicated instrument and origin")
    if not df.outcome.isin(LABELS).all() or not (df.eligible == df.outcome.ne("ineligible")).all():
        raise ValueError("Unknown label or inconsistent feature eligibility")
    utc = pd.to_datetime(df.origin,unit="ms",utc=True)
    if not (utc.dt.strftime("%Y-%m")==df.fold).all():
        raise ValueError("Fold month and UTC origin differ")
    if strict:
        days = pd.date_range("2026-05-01","2026-11-30",tz="UTC")
        observed = utc.dt.normalize().value_counts().reindex(days,fill_value=0)
        if (len(df)!=len(days)*288*14 or df.coin.nunique()!=14 or (observed!=288*14).any()
                or not df.origin.mod(300_000).eq(0).all()
                or not df.input_cutoff.eq(df.origin+1000).all()
                or not df.groupby("origin").coin.nunique().eq(14).all()
                or not np.all(np.diff(np.sort(df.origin.unique()))==300_000)):
            raise ValueError("Incomplete theoretical schedule")
    cols=[*ARMS,"hit","neither_p","ambiguous_p"]
    a = df.loc[df.eligible,cols].to_numpy(dtype=float)
    if (not np.isfinite(a).all() or (a<0).any() or (a>1).any() or
            not np.allclose(a[:,3:].sum(1),1.,atol=2e-6,rtol=0) or not np.allclose(a[:,0],.5)):
        raise ValueError("Invalid eligible forecast probability")
    if df.loc[~df.eligible,cols].notna().any().any():
        raise ValueError("Ineligible rows carry forecasts")


def add_scores(df):
    out=df.copy()
    out["day"]=pd.to_datetime(out.origin,unit="ms",utc=True).dt.normalize().dt.tz_localize(None)
    outcomes=out.outcome.to_numpy()
    resolved=np.isin(outcomes,["upper","lower"])
    known=resolved|np.isin(outcomes,["neither","ambiguous"])
    for arm in ARMS:
        side=out[arm].to_numpy(float)
        out["conditional_"+arm]=np.where(resolved,(side-(outcomes=="upper"))**2,np.nan)
        q=np.column_stack([out.hit*side,out.hit*(1.-side),out.neither_p,out.ambiguous_p])
        truth=np.column_stack([outcomes==label for label in LABELS[:4]])
        out["four_class_"+arm]=np.where(known,((q-truth)**2).sum(1),np.nan)
    return out


def groups(df, details=True):
    yield "all","all",df
    for key in ("fold","coin","high_vol"):
        for value,g in df.groupby(key,observed=True):
            yield key,str(value),g
    if details:
        for (f,c),g in df.groupby(["fold","coin"],observed=True):
            yield "fold_coin",str(f)+"|"+str(c),g


def coverage(df,volatility_groups=False):
    """Date × coin is the finest reported denominator, and includes wholly ineligible days."""
    data=df[["day","coin","fold"]].copy()
    keys=["day","coin","fold"]
    if volatility_groups:
        if df.loc[df.eligible,"high_vol"].isna().any():
            raise ValueError("Missing predecision volatility stratum for an eligible row")
        data["volatility_group"]=np.where(~df.eligible,"feature_ineligible",
              np.where(df.high_vol.fillna(False),"high","lower"))
        keys=["fold","coin","volatility_group"]
    for label in LABELS:
        data[label]=(df.outcome==label).astype(int)
    data["scheduled"]=1
    data["eligible"]=df.eligible.astype(int)
    data["complete_hour"]=df.full_hour.astype(int)
    data["resolved_any"]=df.outcome.isin(["upper","lower"]).astype(int)
    data["known_any"]=df.outcome.isin(LABELS[:4]).astype(int)
    data["resolved_complete"]=(df.outcome.isin(LABELS[:2]) & df.full_hour).astype(int)
    data["known_complete"]=(df.outcome.isin(LABELS[:4]) & df.full_hour).astype(int)
    return data.groupby(keys,sort=True,observed=True)[["scheduled","eligible",*LABELS,"complete_hour","resolved_any",
                                      "known_any","resolved_complete","known_complete"]].sum().reset_index()


def score_groups(df):
    records=[]
    daily=[]
    concentration=[]
    dates=pd.date_range(df.day.min(),df.day.max())
    for key,val,part in groups(df):
        for subset,g in (("available",part),("full_hour",part[part.full_hour])):
            for kind in TYPES:
                cols=[kind+"_"+a for a in ARMS]
                by_day=g.groupby("day")[cols].mean().reindex(dates)
                by_day.columns=ARMS
                n=g.groupby("day")[cols[0]].count().reindex(dates,fill_value=0)
                for a,b in PAIRS:
                    gain=by_day[b]-by_day[a]
                    scored=int(n.sum())
                    names=dict(group=key,value=val,subset=subset,score=kind,challenger=a,control=b)
                    records.append(dict(**names,scored=scored,days=int(gain.count()),
                                        challenger_loss=by_day[a].mean(),control_loss=by_day[b].mean(),
                                        gain=gain.mean(),wins=int((gain>0).sum()),ties=int((gain==0).sum())))
                    if key=="all":
                        daily.extend(dict(**names,day=index.strftime("%Y-%m-%d"),n=int(n[index]),
                                          challenger_loss=by_day.at[index,a],control_loss=by_day.at[index,b],
                                          gain=v) for index,v in gain.items())
                        finite=gain.dropna()
                        if len(finite):
                            absolute=finite.abs().sort_values(ascending=False)
                            k=min(5,len(finite))
                            magnitude=float(absolute.sum())
                            concentration.append(dict(**names,positive_days=int((finite>0).sum()),
                                 negative_days=int((finite<0).sum()),zero_days=int((finite==0).sum()),
                                 largest_abs_day=absolute.index[0].strftime("%Y-%m-%d") if magnitude>0 else None,
                                 top5_share_abs=float(absolute.head(k).sum()/magnitude) if magnitude>0 else np.nan,
                                 gain_without_top5_abs=finite.drop(absolute.index[:k]).mean()))
    return pd.DataFrame(records),pd.DataFrame(daily),pd.DataFrame(concentration)


def calibration_fit(prob, y, weights):
    # Unpenalized descriptive calibration fit, with unidentified slopes reported as missing.
    result=dict(intercept=np.nan,slope=np.nan,status="unavailable")
    if not len(prob):return result
    if np.min(prob)<=0 or np.max(prob)>=1:
        return {**result,"status":"infinite_logit"}
    x=np.log(prob/(1.-prob))
    if np.ptp(x)<1.e-10:
        return {**result,"status":"constant_probability"}
    if min(y)==max(y):
        return {**result,"status":"single_class"}
    if max(x[y==0])<=min(x[y==1]) or max(x[y==1])<=min(x[y==0]):
        return {**result,"status":"separation"}
    xbar=np.average(x,weights=weights)
    xsd=np.sqrt(np.average((x-xbar)**2,weights=weights))
    z=(x-xbar)/xsd
    w=weights/weights.sum()
    def obj(v):
        eta=v[0]+v[1]*z
        err=w*(expit(eta)-y)
        return np.sum(w*(np.logaddexp(0.,eta)-y*eta)),np.array([err.sum(),np.sum(err*z)])
    fit=minimize(obj,[0.,0.],jac=True,method="BFGS",options={"gtol":1.e-9})
    if not fit.success and np.max(np.abs(fit.jac))>1.e-7:
        return {**result,"status":"numerical_failure"}
    slope=float(fit.x[1]/xsd)
    return dict(intercept=float(fit.x[0]-slope*xbar),slope=slope,status="estimated")


def calibration(df):
    summary=[]; bins=[]
    for key,val,part in groups(df,details=False):
        for subset,subset_rows in (("available",part),("full_hour",part[part.full_hour])):
            g=subset_rows[subset_rows.outcome.isin(LABELS[:2])]
            weights=1./g.groupby("day").day.transform("size").to_numpy(float)
            y=g.outcome.eq("upper").to_numpy(dtype=float)
            for arm in ARMS:
                p=g[arm].to_numpy(float)
                names=dict(group=key,value=val,subset=subset,arm=arm)
                summary.append(dict(**names,n=len(g),days=g.day.nunique(),
                    mean_predicted_minus_realized=np.average(p-y,weights=weights) if len(g) else np.nan,
                    **calibration_fit(p,y,weights)))
                idx=np.minimum(np.searchsorted(EDGES,p,side="right")-1,9)
                for j in range(10):
                    use=idx==j
                    bins.append(dict(**names,lo=EDGES[j],hi=EDGES[j+1],n=int(use.sum()),
                        day_weight=weights[use].sum(),prob=np.average(p[use],weights=weights[use]) if use.any() else np.nan,
                        realized=np.average(y[use],weights=weights[use]) if use.any() else np.nan))
    return pd.DataFrame(summary),pd.DataFrame(bins)


def uncertainty(daily):
    """Identical contiguous circular UTC-day draws for every comparison and instrument."""
    dates=np.sort(daily.day.unique())
    rng=np.random.default_rng(20261202)
    rows=[]
    for block in (3,7,14):
        starts=rng.integers(len(dates),size=(9999,(len(dates)+block-1)//block))
        idx=((starts[:,:,None]+np.arange(block))%len(dates)).reshape(9999,-1)[:,:len(dates)]
        for (subset,score,a,b),g in daily.groupby(["subset","score","challenger","control"]):
            gains=g.set_index("day").gain.reindex(dates).to_numpy()
            sample=gains[idx]
            den=np.isfinite(sample).sum(1)
            means=np.divide(np.nansum(sample,axis=1),den,out=np.full(len(den),np.nan),where=den>0)
            good=means[np.isfinite(means)]
            low,high=np.quantile(good,[.025,.975]) if len(good) else (np.nan,np.nan)
            rows.append(dict(subset=subset,score=score,challenger=a,control=b,block_days=block,
                            draws=9999,finite_draws=len(good),low=low,high=high))
    return pd.DataFrame(rows)


def all_bounds(df):
    output=[]; daily=[]
    for population,frame in (("mature_eligible",df[df.eligible & df.outcome.ne("immature")]),
                             ("eligible_including_immature",df[df.eligible])):
        g=frame.reset_index(drop=True)
        day_groups=list(g.groupby("day").indices.items())
        outcome=g.outcome.map(dict(zip(LABELS[:4],range(4)))).fillna(-1).to_numpy(int)
        for kind in TYPES:
            for a,b in PAIRS:
                bounds=bounds_per_day(day_groups,g[b].to_numpy(),g[a].to_numpy(),g.hit.to_numpy(),outcome,kind)
                labels=dict(population=population,score=kind,challenger=a,control=b)
                output.append(dict(**labels,eligible_in_scope=len(g),**calendar_bounds(bounds)))
                daily.extend(dict(**labels,**row) for row in bounds)
    return pd.DataFrame(output),pd.DataFrame(daily)


def exclusion_sensitivity(df):
    """Repool each remaining day after dropping one instrument; preserve day weights."""
    result=[]
    for subset,g in (("available",df),("full_hour",df[df.full_hour])):
        for kind in TYPES:
            for a,b in PAIRS:
                gain=g[kind+"_"+b]-g[kind+"_"+a]
                base=gain.groupby(g.day).agg(["sum","count"])
                by_coin=gain.groupby([g.coin,g.day]).agg(["sum","count"])
                for coin,cc in by_coin.groupby(level=0):
                    reduced=base-cc.droplevel(0).reindex(base.index,fill_value=0)
                    valid=reduced[reduced["count"]>0]
                    result.append(dict(subset=subset,score=kind,challenger=a,control=b,excluded_coin=coin,
                                       days=len(valid),scored=int(valid["count"].sum()),
                                       gain=(valid["sum"]/valid["count"]).mean()))
    return pd.DataFrame(result)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    protocol = Path(__file__).resolve().parents[1]/"direction/PROTOCOL.md"
    expected = "3c4db3226cfb4e01243c360db44094026cb64477b856cd28e0652fa048331898"
    if hashlib.sha256(protocol.read_bytes()).hexdigest()!=expected:
        raise ValueError("This scoring implementation belongs to the sealed seven-month protocol")
    df=pd.read_parquet(args.predictions)
    validate(df)
    df=add_scores(df)
    args.output.mkdir(parents=True,exist_ok=True)
    loss_columns=[kind+"_"+arm for kind in TYPES for arm in ARMS]
    df[["origin","coin","fold","eligible","outcome","full_hour",*loss_columns]].to_parquet(
        args.output/"observation_losses.parquet",index=False,compression="zstd")
    scores,daily,concentration=score_groups(df)
    cal,bins=calibration(df)
    bounds,bdays=all_bounds(df)
    for name,frame in (("scores",scores),("daily",daily),("concentration",concentration),
                       ("coverage",coverage(df)),("coverage_by_volatility",coverage(df,True)),
                       ("calibration",cal),("reliability",bins),
                       ("uncertainty",uncertainty(daily)),("missing_bounds",bounds),
                       ("missing_bounds_daily",bdays),("leave_one_coin_out",exclusion_sensitivity(df))):
        frame.to_csv(args.output/(name+".csv"),index=False,float_format="%.12g")
    with args.predictions.open("rb") as f:digest=hashlib.file_digest(f,"sha256").hexdigest()
    (args.output/"receipt.json").write_text(json.dumps(dict(predictions_sha256=digest,rows=len(df),
        instruments=sorted(df.coin.unique()),months=sorted(df.fold.unique()),
        dates=df.day.nunique(),counts={k:int(v) for k,v in df.outcome.value_counts().items()}),indent=2)+"\n")


if __name__=="__main__":
    main()
