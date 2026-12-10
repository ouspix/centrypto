"""Reproduce the two retrospective periods and their common-workload comparisons."""
import json
import sys

import numpy as np
import pandas as pd
import torch
from scaled_data import ar, STUDY, WORK, EVIDENCE, HORIZONS, grade
from scaled_net import Warning, setup, reference_logits

sys.path.insert(0,str(ar.HERE.parents[1]/"dsp-vvv-lit-alarms"))
from alarms import greedy, exact_budget


@torch.inference_mode()
def predict():
    device = setup()
    path = EVIDENCE/"historical.pt"
    assert ar.digest(path) == json.loads((EVIDENCE/"historical.json").read_text())["checkpoint"]
    cp = torch.load(path,weights_only=True,map_location="cpu")
    assert cp["train_end_exclusive"] == ar.DEV and cp["coins"] == ar.COINS
    model = Warning().to(device)
    model.load_state_dict(cp["state"])
    model.eval()
    width = np.load(WORK/"width.npy",mmap_mode="r")
    start = ar.ix(ar.DEV)
    ref = reference_logits(width[start:],ar.read("recent")[start:],cp["profile"])
    p = np.lib.format.open_memmap(WORK/"historical-probabilities.npy",mode="w+",
            dtype="float32",shape=(len(ref),*ref.shape[1:],2))
    for i in range(0,len(ref),512):
        j = min(len(ref),i+512)
        w = width[start+i:start+j]
        inputs = [torch.as_tensor(np.array(part),device=device) for part in
                  (ar.read("x")[start+i:start+j],ar.read("eligible")[start+i:start+j],
                   np.log(np.where(np.isfinite(w),w,1.)),ref[i:j])]
        p[i:j,...,0] = model(*inputs).sigmoid().cpu().numpy()
        p[i:j,...,1] = torch.sigmoid(inputs[-1]).cpu().numpy()
        p[i:j][~np.isfinite(w)] = np.nan
    p.flush()
    return p


def slices(length):
    a,b,c = (ar.ix(d) for d in (ar.DEV,ar.JUNE,ar.PIVOT))
    return [("fit",0,a),("dev",a,b),("early",b,c),("late",c,length),("all_fit",0,length)]


def blocks(n):
    rng = np.random.default_rng(7)
    starts = rng.integers(n,size=(2000,(n+6)//7,1))
    return ((starts+np.arange(7))%n).reshape(2000,-1)[:,:n]


def score():
    p = predict()
    codes = np.load(WORK/"outcome.npy",mmap_mode="r")
    w = np.load(WORK/"width.npy",mmap_mode="r")
    phases = slices(len(codes))
    origin = ar.ix(ar.DEV)
    dev_len = ar.ix(ar.JUNE)-origin
    thresholds = np.nanquantile(p[:dev_len],.9,axis=0)
    assert np.isfinite(thresholds).all()
    ar.savej(EVIDENCE/"thresholds.json", dict(arms=["network","volatility"],coins=ar.COINS,
             horizons=HORIZONS,thresholds=thresholds.tolist()))
    cover, daily, summaries, ledgers = [],[],[],[]
    last = np.zeros((len(ar.COINS),len(HORIZONS),3),dtype=int)
    for period,a,b in phases:
        labels = grade(codes,a,b)
        for j,h in enumerate(HORIZONS):
            valid = np.isfinite(w[a:b,:,j])
            yy = labels[:,:,j]
            assert not np.any((yy>=0)&~valid)
            for k,coin in enumerate(ar.COINS):
                widths = w[a:b,k,j][valid[:,k]]
                cover.append(dict(period=period,coin=coin,horizon=h,original_active=int(ar.read("active")[a:b,k].sum()),
                        eligible=len(widths),known=int((yy[:,k]>=0).sum()),hits=int((yy[:,k]==1).sum()),
                        median_width_pct=100*np.median(widths) if len(widths) else np.nan))
            if period not in ("early","late"):
                continue
            probs = p[a-origin:b-origin,:,j]
            for i in range(0,len(yy),1440):
                z = slice(i,i+1440)
                k = yy[z]>=0
                truth = yy[z][k]
                if len(truth):
                    loss = np.square(probs[z][k]-truth[:,None]).mean(axis=0,dtype=np.float64)
                    daily.append(dict(period=period,horizon=h,day=i//1440,known=len(truth),
                                      network=loss[0],volatility=loss[1]))
            summaries.append(dict(period=period,horizon=h,eligible=int(valid.sum()),known=int((yy>=0).sum()),
                        hits=int((yy==1).sum()),median_width_pct=float(np.nanmedian(w[a:b,:,j])*100)))
            for k,coin in enumerate(ar.COINS):
                times = np.flatnonzero(valid[:,k])+a
                picks = []
                for arm in (0,1):
                    p_arm = probs[times-a,k,arm]
                    picks.append(greedy(times[p_arm>=thresholds[k,j,arm]],last[k,j,arm]))
                matched,_,_ = exact_budget(times,probs[times-a,k,1],len(picks[0]),last[k,j,2])
                for arm,(name,indices) in enumerate(zip(("network","volatility","volatility_matched"),[*picks,matched])):
                    if not len(indices):
                        continue
                    last[k,j,arm] = indices[-1]+60
                    local = indices-a
                    code = codes[indices,k,j]
                    bounded = np.where(np.abs(code)>b-indices,-(b-indices),code).astype(np.int8)
                    ledgers.append(pd.DataFrame(dict(period=period,coin=coin,horizon=h,arm=name,
                              origin=ar.START+indices*ar.MIN,probability=probs[local,k,min(arm,1)],
                              width_pct=w[indices,k,j]*100,grade=yy[local,k],touch_code=bounded)))
    cover = pd.DataFrame(cover)
    cover.to_csv(EVIDENCE/"coverage.csv",index=False)
    pd.DataFrame(summaries).to_csv(EVIDENCE/"opportunities.csv",index=False)
    df = pd.concat(ledgers,ignore_index=True)
    for _,g in df.groupby(["arm","coin","horizon"]):
        assert np.all(np.diff(np.sort(g.origin))>=60*ar.MIN)
    vol_counts = df.groupby(["period","coin","horizon","arm"]).size().unstack(fill_value=0)
    assert (vol_counts.network == vol_counts.volatility_matched).all()
    df.to_parquet(WORK/"alerts.parquet",index=False)
    df["hit"] = df.grade==1
    df["identified"] = df.grade>=0
    def summary(keys):
        g = df.groupby(keys).agg(issued=("grade","size"),known=("identified","sum"),hits=("hit","sum"),
                                 median_alert_width_pct=("width_pct","median"),mean_probability=("probability","mean"))
        g["unknown"] = g.issued-g.known
        g["precision"] = g.hits/g.known
        g["lower"] = g.hits/g.issued
        g["upper"] = (g.hits+g.unknown)/g.issued
        return g
    summary(["period","horizon","arm","coin"]).to_csv(EVIDENCE/"by-coin.csv")
    scorecard = summary(["period","horizon","arm"])
    scorecard.to_csv(EVIDENCE/"alerts.csv")
    daily = pd.DataFrame(daily)
    daily.to_csv(EVIDENCE/"daily.csv",index=False)
    comparisons = []
    for (period,h),g in daily.groupby(["period","horizon"]):
        diff = (g.volatility-g.network).to_numpy()
        assert g.day.tolist()==list(range(len(diff)))
        draws = blocks(len(diff))
        low,high = np.quantile(diff[draws].mean(1),[.025,.975])
        selected = df[(df.period==period)&(df.horizon==h)].copy()
        start = ar.JUNE if period=="early" else ar.PIVOT
        selected["day"] = (selected.origin-start)//(1440*ar.MIN)
        rates = []
        for arm in ("network","volatility_matched"):
            totals = selected[selected.arm==arm].groupby("day")[["hit","identified"]].sum().reindex(g.day,fill_value=0)
            rates.append(totals.hit.to_numpy()[draws].sum(1)/totals.identified.to_numpy()[draws].sum(1))
        pl,pu = np.quantile(rates[0]-rates[1],[.025,.975])
        comparisons.append(dict(period=period,horizon=h,days=len(diff),network_brier=g.network.mean(),
                  vol_brier=g.volatility.mean(),brier_gain=diff.mean(),gain_lo7=low,gain_hi7=high,
                  matched_precision_gain=scorecard.loc[(period,h,"network"),"precision"]-
                     scorecard.loc[(period,h,"volatility_matched"),"precision"],
                  precision_lo7=pl,precision_hi7=pu))
    pd.DataFrame(comparisons).to_csv(EVIDENCE/"comparisons.csv",index=False)
    ar.savej(EVIDENCE/"results.json",dict(code=ar.digest(STUDY/"scaled_score.py"),start=int(ar.DEV),
            forecasts=ar.digest(WORK/"historical-probabilities.npy"),ledger=ar.digest(WORK/"alerts.parquet"),
            arms=["network","volatility"],horizons=HORIZONS))
    print(scorecard.to_string(),flush=True)


if __name__ == "__main__":
    score()
