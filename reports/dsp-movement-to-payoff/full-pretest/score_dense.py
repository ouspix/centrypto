"""Compare both dense fits, the original June fits and cash on identical clocks."""
import argparse
import json

import numpy as np
import pandas as pd
import torch

from dense_panel import ar, OUT, EVID, PRIOR, PRIOR_EVID, CUTOFF, HORIZONS, FUNDING_VALUATION, setup_dirs, hashes
from payoff_eval import causal, freeze, account, CUTS
from payoff_net import Payoff, setup, data_inputs, infer
from shared import block_interval


def development_threshold(scores, eligible):
    """Reproduce the original per-clock maximum then its July 95th percentile."""
    maxima = np.where(eligible[..., None], scores, -np.inf).reshape(len(scores), -1).max(axis=1)
    observed = maxima[np.isfinite(maxima)]
    return float(np.quantile(observed, .95)) if len(observed) else np.inf


def grade(model, seed, label, values, panel, maturity, quantile):
    records=[]
    details=[]
    daily=[]
    t=panel["t"]
    truth=panel["target"]
    for ix,k in ((3,"early"),(4,"late")):
        use=panel["section"]==ix
        scheduled=panel["mask"]&maturity[:,None,:]
        actual=truth[use]
        valid=np.isfinite(actual)&scheduled[use,...,None]
        v=values[use]
        mse=float(np.mean((v[valid]-actual[valid])**2)) if model!="cash" else np.nan
        cancelled=panel["cancel"][use,:,None]&scheduled[use]
        assert not np.isfinite(actual[cancelled]).any()
        observed=int(valid.sum())+2*int(cancelled.sum())
        submission_mse=(np.square(v[valid]-actual[valid]).sum(dtype=np.float64)
                        +np.square(v[cancelled]).sum(dtype=np.float64))/observed if model!="cash" and observed else np.nan
        for rule in ("all","5","10","15","30","development_quantile"):
            if model=="cash" and rule!="all":
                continue
            hurdle=quantile if rule=="development_quantile" else 0.
            orders=freeze(t,use,scheduled,values,model,rule,hurdle)
            scenarios=("base","stress5","delay10","fee","zero","certifiable_strict","short_reserve") if rule=="all" else ("base",)
            for scenario in scenarios:
                alt=scenario=="short_reserve"
                out,frame=account(orders,panel,k,"base" if alt else scenario,CUTS[ix],CUTS[ix+1],keep_unknown=not alt)
                row=dict(model=model,seed=seed,fit=label,period=k,policy=rule,threshold_bp=hurdle,scheduled=int(use.sum()),
                         eligible=int(2*scheduled[use].sum()),actions_priced=int(valid.sum()),payoff_mse=mse,
                         known_submission_actions=observed,payoff_mse_per_submission=submission_mse,
                         funding_valuation=FUNDING_VALUATION)
                records.append(out|row|dict(scenario=scenario))
                details.append(frame.assign(model=model,seed=seed,fit=label,period=k,policy=rule,scenario=scenario))
                if rule=="all" and scenario=="base":
                    day=1440*ar.MIN
                    calendar=np.arange(CUTS[ix]//day,(CUTS[ix+1]-1)//day+1)
                    x=frame.net.groupby(frame.origin//day).sum().reindex(calendar,fill_value=0)
                    daily.extend(dict(model=model,seed=seed,fit=label,period=k,day=d,net=y) for d,y in x.items())
    return records,details,daily


def main(mode):
    setup_dirs()
    device=setup()
    old_panel=PRIOR/"panel.npz"
    p=json.loads((PRIOR_EVID/"panel-manifest.json").read_text())
    assert ar.digest(old_panel)==p["outputs"][str(old_panel.relative_to(ar.ROOT))]
    p=json.loads((PRIOR_EVID/"training.json").read_text())
    select=json.loads((EVID/(mode+"-training.json")).read_text())
    with np.load(old_panel) as f:
        section=f["section"]
        use=section>=3
        dev=section==2
        dev_mask=f["mask"][dev] & f["mature"][dev,None,:]
        prior_dev=dev[section>=2]
        panel={k:f[k][use] for k in f.files}
    x=causal(panel["idx"])
    records=[]
    ledgers=[]
    daily=[]
    output={}
    def append(graded):
        a,b,c=graded
        records.extend(a);ledgers.extend(b);daily.extend(c)
    flat=np.full((*panel["mask"].shape,2),-1.,dtype="float32")
    append(grade("cash",0,"cash",flat,panel,panel["mature"],0))
    for row in select["fits"]:
        arm,seed=row["model"],row["seed"]
        name=f"{arm}-{seed}-base"
        ck=OUT/row["weights"]
        assert ar.digest(ck)==row["refit"]["checkpoint"]
        weights=torch.load(ck,map_location="cpu",weights_only=True)
        assert weights["stamp"]["stage"]=="refit" and row["refit"]["last_clock"]<CUTOFF
        if not output:
            data=data_inputs(panel,weights,device,x)
        net=Payoff(arm).to(device)
        net.load_state_dict(weights["weights"])
        new,*_=infer(net,data,np.arange(use.sum()))
        file=OUT/(f"{mode}-{arm}-{seed}-predictions.npy")
        np.save(file,new)
        output.update(hashes([file]))
        oldfile=PRIOR/(name+"-predictions.npy")
        assert ar.digest(oldfile)==p["predictions"][str(oldfile.relative_to(ar.ROOT))]
        old_scores=np.load(oldfile,mmap_mode="r")
        june_threshold=development_threshold(old_scores[prior_dev],dev_mask)
        old=old_scores[~prior_dev]
        assert old.shape==new.shape
        cutoff=row["select"]["best"]["dev_threshold"]
        append(grade(arm,seed,mode,new,panel,panel["mature"],cutoff))
        append(grade(arm,seed,"June",old,panel,panel["mature"],june_threshold))
    table=pd.DataFrame(records)
    table.to_csv(EVID/(mode+"-scorecard.csv"),index=False)
    tape=OUT/(mode+"-portfolio.parquet")
    pd.concat(ledgers,ignore_index=True).to_parquet(tape,index=False)
    days=pd.DataFrame(daily)
    days.to_csv(EVID/(mode+"-daily.csv"),index=False)
    interval=[]
    for seed in (17,29,43):
        for period in ("early","late"):
            f=days[(days.fit==mode)&(days.seed==seed)&(days.period==period)]
            wide=f.pivot(index="day",columns="model",values="net")
            for label,y in (("J0 vs cash",wide["J0"]),("J1 vs cash",wide["J1"]),("J1 vs J0",wide["J1"]-wide["J0"])):
                lo,hi=block_interval(y)
                interval.append(dict(seed=seed,period=period,comparison=label,identified_net=y.sum(),lo7=lo,hi7=hi))
    pd.DataFrame(interval).to_csv(EVID/(mode+"-intervals.csv"),index=False)
    ar.savej(EVID/(mode+"-evaluation.json"),dict(previous_panel=ar.digest(old_panel),previous_outer_n=int(use.sum()),
              training_cutoff=int(CUTOFF),evaluation_cutoff=int(CUTS[-1]),
              evaluation_periods=[[int(a),int(b)] for a,b in zip(CUTS[3:5],CUTS[4:6])],
              funding_valuation=FUNDING_VALUATION,
              predictions=output,outputs=hashes([tape,EVID/(mode+"-scorecard.csv")])))
    print(table.query("policy=='all' and scenario in ['base','stress5'] and fit!='June'")[
          ["model","seed","period","scenario","orders","priced","unknown","net","roi_pct"]].to_string(index=False),flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mode",choices=("full","available","proxy","submission"),default="full")
    main(cli.parse_args().mode)
