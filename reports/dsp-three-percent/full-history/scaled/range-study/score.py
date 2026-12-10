"""Grade the frozen replacement and both comparison rankings on the revised outcomes."""
import json
import sys
import numpy as np
import pandas as pd
from range_data import ar, base, WORK, EVID, HORIZONS, grade
sys.path.insert(0,str(ar.HERE.parents[1]/"dsp-vvv-lit-alarms"))
from alarms import greedy, exact_budget


def run():
    pfile=WORK/"historical-probabilities.npy"; oldfile=base.WORK/"historical-probabilities.npy"
    assert ar.digest(pfile)==json.loads((EVID/"predictions.json").read_text())["sha256"]
    assert ar.digest(oldfile)==json.loads((base.EVIDENCE/"results.json").read_text())["forecasts"]
    p=np.load(pfile,mmap_mode="r"); old=np.load(oldfile,mmap_mode="r")[...,0]
    codes=np.load(WORK/"outcome.npy",mmap_mode="r"); w=np.load(WORK/"width.npy",mmap_mode="r")
    offset=ar.ix(ar.DEV); june=ar.ix(ar.JUNE); pivot=ar.ix(ar.PIVOT)
    cuts=np.nanquantile(p[:june-offset,...,0],.9,axis=0)
    assert np.isfinite(cuts).all()
    ar.savej(EVID/"thresholds.json",dict(coins=ar.COINS,horizons=HORIZONS,may_cutoffs=cuts.tolist()))
    ledger=[]; matched=[]; daily=[]; stats=[]
    next_issued=np.zeros(cuts.shape,int); next_match=np.zeros((*cuts.shape,3),int)
    for period,a,b in [("early",june,pivot),("late",pivot,len(w))]:
        labels=grade(codes,a,b); scores=p[a-offset:b-offset]; older=old[a-offset:b-offset]
        for j,h in enumerate(HORIZONS):
            y=labels[:,:,j]; known=y>=0
            for block in range(0,len(y),1440):
                sl=slice(block,block+1440); mask=known[sl]; pred=scores[sl,:,j][mask]
                if len(pred):
                    losses=np.square(pred-y[sl][mask][:,None]).mean(axis=0,dtype=np.float64)
                    daily.append(dict(period=period,h=h,day=block//1440,known=len(pred),net=losses[0],simple=losses[1]))
            for k,coin in enumerate(ar.COINS):
                v=scores[:,k,j,0]; simple=scores[:,k,j,1]; prev=older[:,k,j]
                eligible=np.isfinite(v)
                assert np.array_equal(eligible,np.isfinite(w[a:b,k,j]))
                clocks=np.flatnonzero(eligible & (v>=cuts[k,j]))+a
                taken=greedy(clocks,next_issued[k,j]); pos=taken-a
                if len(pos):next_issued[k,j]=taken[-1]+60
                code=codes[taken,k,j]
                consumed=np.where(np.abs(code)>b-taken,-(b-taken),code)
                ledger.append(pd.DataFrame(dict(period=period,coin=coin,horizon=h,origin=ar.START+taken*ar.MIN,
                         probability=v[pos],width_pct=100*w[taken,k,j],grade=y[pos,k],touch_code=consumed)))
                common=np.flatnonzero(eligible & np.isfinite(prev))+a
                ref=greedy(common[v[common-a]>=cuts[k,j]],next_match[k,j,0])
                budget=min(len(ref),*(len(greedy(common,next_match[k,j,i])) for i in [1,2]))
                for idx,(name,raw) in enumerate([("network",v),("volatility",simple),("previous",prev)]):
                    pick=ref[:budget] if idx==0 else exact_budget(common,raw[common-a],budget,next_match[k,j,idx])[0]
                    if len(pick):next_match[k,j,idx]=pick[-1]+60
                    yy=y[pick-a,k]
                    matched.append(dict(period=period,horizon=h,coin=coin,arm=name,issued=len(pick),known=(yy>=0).sum(),
                                     hits=(yy==1).sum(),unknown=(yy<0).sum()))
                stats.append(dict(period=period,horizon=h,coin=coin,eligible=eligible.sum(),known=known[:,k].sum(),
                                  hits=(y[:,k]==1).sum(),median_width_pct=np.nanmedian(w[a:b,k,j])*100))
    df=pd.concat(ledger,ignore_index=True)
    for _,g in df.groupby(["coin","horizon"]):
        assert np.all(np.diff(np.sort(g.origin))>=60*ar.MIN)
    df.to_parquet(WORK/"alerts.parquet",index=False)
    summaries=[]
    for cutoff in (0,20,30,40,50):
        selected=df[df.probability.astype(float)>=cutoff/100]
        for period in ("early","late"):
            for h in HORIZONS:
                z=selected[(selected.period==period)&(selected.horizon==h)]
                summaries.append(dict(period=period,horizon=h,cutoff_pct=cutoff,alerts=len(z),hits=(z.grade==1).sum(),
                     too_soon=z.touch_code.isin([1,2]).sum(),unknown=(z.grade<0).sum(),
                     median_width_pct=z.width_pct.median(),mean_prob=z.probability.mean()))
    pd.DataFrame(summaries).to_csv(EVID/"alerts.csv",index=False)
    pd.DataFrame(matched).to_csv(EVID/"matched-by-coin.csv",index=False)
    pd.DataFrame(stats).to_csv(EVID/"coverage.csv",index=False)
    days=pd.DataFrame(daily);days.to_csv(EVID/"daily-brier.csv",index=False)
    rows=[]
    for (period,h),g in days.groupby(["period","h"]):
        delta=(g.simple-g.net).to_numpy();rng=np.random.default_rng(7);n=len(delta)
        assert g.day.tolist()==list(range(n))
        idx=((rng.integers(n,size=(2000,(n+6)//7,1))+np.arange(7))%n).reshape(2000,-1)[:,:n]
        lo,hi=np.quantile(delta[idx].mean(1),[.025,.975])
        rows.append(dict(period=period,horizon=h,network=g.net.mean(),simple=g.simple.mean(),gain=delta.mean(),lo7=lo,hi7=hi))
    pd.DataFrame(rows).to_csv(EVID/"brier.csv",index=False)
    ar.savej(EVID/"score.json",dict(alerts=ar.digest(WORK/"alerts.parquet"),forecast=ar.digest(pfile)))
    print(pd.DataFrame(summaries).query("horizon==5").to_string(index=False),flush=True)


if __name__=="__main__":
    run()
