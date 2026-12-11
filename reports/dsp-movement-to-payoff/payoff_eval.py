"""Fit the registered arms, seal action forecasts, and evaluate fixed-capital accounts."""
import heapq
import json
import sys
import time

import numpy as np
import pandas as pd
import torch
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

from shared import ROOT, HERE, ar, OUT, EVID, HORIZONS, setup_dirs, block_interval, hashes
from range_data import bars, EVID as RANGE_EVID
from panel import PARTS, CUTS, payoff
from payoff_net import Payoff, data_inputs, fit, infer, setup


def causal(idx):
    features=np.empty((len(idx),len(ar.COINS),16),dtype="float32")
    for coin in range(len(ar.COINS)):
        close,hi,lo=bars(coin)
        close=pd.Series(close)
        ret=np.log(close).diff()*1e4
        vol=np.log(pd.Series(hi)/pd.Series(lo))*1e4
        series=[ret,ret.shift(1),ret.rolling(5,min_periods=5).sum(),
                ret.rolling(15,min_periods=12).sum(),vol,ret.abs().rolling(5,min_periods=4).mean(),
                ret.abs().rolling(15,min_periods=12).mean(),ret.abs().rolling(60,min_periods=45).mean()]
        byscale=[ret.rolling(w,min_periods=int(.8*w)).mean() for w in (5,10,20,40)]
        energy=[np.sqrt((b-a).pow(2).rolling(20,min_periods=16).mean()) for a,b in zip(byscale,byscale[1:])]
        level=np.sqrt(ret.pow(2).rolling(60,min_periods=45).sum())
        # Timing, size, and hour-risk proxies are known at the decision and have different units.
        activity=ret.abs().rolling(5,min_periods=4).mean()/ret.abs().rolling(60,min_periods=45).mean()
        size=ret.abs().rolling(15,min_periods=12).mean()*np.sqrt(5)
        series.extend([activity,size,level,*energy,vol.rolling(15,min_periods=12).mean(),
                       vol.rolling(60,min_periods=45).mean()])
        features[:,coin]=np.stack([v.shift(1).to_numpy()[idx] for v in series],axis=-1)
    return features


def controls(panel, terms, indices):
    x=np.concatenate((np.nan_to_num(terms[...,:8],nan=0).clip(-250,250)/100,
                      ~np.isfinite(terms[...,:8]),
                      np.nan_to_num(np.log(panel["width"]),nan=-12),
                      np.broadcast_to(np.eye(len(ar.COINS))[None,...],(*terms.shape[:2],len(ar.COINS)))),axis=-1)
    fit_idx=panel["section"]==1
    dev=panel["section"]==2
    gross=payoff(panel["entry"][...,None],panel["exit"],panel["factor"],0,0)[0][...,0]
    for arm in ("linear","small_tree","signed_gross_linear"):
        start=time.monotonic()
        values=np.empty((len(indices),len(ar.COINS),4,2),dtype="float32")
        for j,h in enumerate(HORIZONS):
            use=fit_idx[:,None]&panel["mask"][...,j] & np.isfinite(panel["target"][...,j,0])
            if arm!="small_tree":
                y=gross[...,j] if arm=="signed_gross_linear" else panel["target"][...,j,:]
                nn=Ridge(alpha=30.).fit(x[use],y[use])
                estimate=nn.predict(x[indices].reshape(-1,x.shape[-1]))
                if arm=="signed_gross_linear":
                    estimate=np.stack((estimate,-estimate),axis=-1)-14
                values[:,:,j]=estimate.reshape(len(indices),len(ar.COINS),2)
            else:
                for side in range(2):
                    nn=HistGradientBoostingRegressor(max_iter=70,max_leaf_nodes=15,min_samples_leaf=150,
                                                    learning_rate=.07,l2_regularization=10,early_stopping=False,random_state=17)
                    nn.fit(x[use],panel["target"][...,j,side][use])
                    estimate=nn.predict(x[indices].reshape(-1,x.shape[-1]))
                    values[:,:,j,side]=estimate.reshape(len(indices),len(ar.COINS))
        print(arm,"fit",round(time.monotonic()-start,1),flush=True)
        yield arm,values


def freeze(t, period, mask, scores, name, policy, hurdle):
    data=(period[:,None,None]&mask)
    if policy.isdigit():
        data=data&(np.asarray(HORIZONS)==int(policy))[None,None,:]
    flat=np.where(data[...,None],scores,-np.inf).reshape(len(t),-1)
    choose=flat.argmax(1)
    v=flat[np.arange(len(t)),choose]
    take=period&np.isfinite(v)&(v>hurdle)
    return pd.DataFrame(dict(origin=t[take],coin=choose[take]//8,h=(choose[take]//2)%4,
                             side=choose[take]%2,score=v[take],model=name,policy=policy))


def account(orders,panel,label,scenario,earliest,end,keep_unknown=True):
    reserve=100.045
    cash=2500.
    peak=cash;drawdown=0.;maximum_col=0.;deposits=0.;locked=0.
    active={};queue=[];rows=[]
    idx=np.searchsorted(panel["t"],orders.origin)
    for i,r in zip(idx,orders.itertuples(index=False)):
        while queue and queue[0][0]<=r.origin:
            when,coin,profit=heapq.heappop(queue)
            cash+=reserve+profit;locked-=reserve;del active[coin]
            deposits+=profit
            equity=2500+deposits
            peak=max(peak,equity);drawdown=max(drawdown,(peak-equity)/peak*100)
        base=dict(origin=r.origin,coin=r.coin,horizon=HORIZONS[r.h],side=("long","short")[r.side],
                  predicted_bp=r.score,net=np.nan,capital=cash)
        if r.coin in active or cash<reserve:
            rows.append(base|dict(status="blocked"));continue
        ent_name,ent_time,fund=("slow","slow_ms","factor10") if scenario=="delay10" else ("entry","entry_ms","factor")
        p1=panel[ent_name][i,r.coin];p2=panel["exit"][i,r.coin,r.h]
        t1=panel[ent_time][i,r.coin];t2=panel["exit_ms"][i,r.coin,r.h]
        financing=panel[fund][i,r.coin,r.h]
        if panel["cancel"][i,r.coin]:
            rows.append(base|dict(status="cancelled"));continue
        priced=np.isfinite([p1,p2,financing,t1,t2]).all()
        if scenario=="certifiable_strict":
            priced=priced and panel["strict"][i,r.coin,r.h]
        if not priced:
            release=(end if keep_unknown else min(end,r.origin+(HORIZONS[r.h]+1)*ar.MIN))
            if "verified_close_ms" in panel:
                closed=panel["verified_close_ms"][i,r.coin,r.h]
                if np.isfinite(closed):
                    release=int(closed)
            heapq.heappush(queue,(release,r.coin,0.))
            active[r.coin]=release;cash-=reserve;locked+=reserve
            maximum_col=max(locked,maximum_col)
            rows.append(base|dict(status="unknown",release_ms=release));continue
        fee,slip={"zero":(0,0),"fee":(4.5,0),"stress5":(4.5,5)}.get(scenario,(4.5,2.5))
        y,g,f,k,fu=[float(z[r.side]/100) for z in payoff(np.array(p1),np.array(p2),np.array(financing),fee,slip)]
        assert t1>=r.origin+2000 and r.origin+HORIZONS[r.h]*ar.MIN<=t2<end
        heapq.heappush(queue,(int(t2),r.coin,y));active[r.coin]=int(t2)
        cash-=reserve;locked+=reserve;maximum_col=max(locked,maximum_col)
        rows.append(base|dict(status="priced",net=y,gross=g,fees=f,slip=k,funding=fu,entry_ms=t1,
                             exit_ms=t2,entry=p1,exit=p2))
    for _,_,profit in sorted(queue):
        cash+=reserve+profit;deposits+=profit
        equity=2500+deposits
        peak=max(peak,equity);drawdown=max(drawdown,(peak-equity)/peak*100)
    frame=pd.DataFrame(rows,columns=["origin","coin","horizon","side","predicted_bp","net","capital","status","gross","fees","slip","funding",
                                      "entry_ms","exit_ms","entry","exit","release_ms"])
    net=frame.net.sum();count=int(frame.status.eq("priced").sum()); unknown=int(frame.status.eq("unknown").sum())
    np.testing.assert_allclose(cash,2500+net,atol=1e-8)
    if count:
        np.testing.assert_allclose(net,frame.gross.sum()-frame.fees.sum()-frame.slip.sum()+frame.funding.sum(),atol=1e-8)
    clipped=dict(scenario=scenario,orders=len(frame),priced=count,unknown=unknown,blocked=int(frame.status.eq("blocked").sum()),
                 cancelled=int(frame.status.eq("cancelled").sum()),net=net,net_per_priced=net/count if count else np.nan,
                 unknown_mean_to_offset=-net/unknown if unknown else np.nan,
                 roi_pct=net/25 if not unknown else np.nan,gross=frame.gross.sum(),fees=frame.fees.sum(),slip=frame.slip.sum(),
                 funding=frame.funding.sum(),turnover_notional=count*200,max_reserved=maximum_col,
                 closed_equity_drawdown_pct=drawdown)
    return clipped,frame


def optional_data(data,terms,mode,fit_mask):
    if mode in ("base","no_peer"):return data
    if mode.startswith("dsp"):
        raw=terms[...,11:14]
    else:
        col={"timing":8,"size":9,"rv":10}[mode];raw=terms[...,col:col+1]
    mean=np.nanmedian(raw[fit_mask],axis=(0,1))
    scale=np.maximum(np.nanstd(raw[fit_mask],axis=(0,1)),.001)
    alt=np.zeros((*terms.shape[:2],6),np.float32)
    n=raw.shape[-1]
    if mode!="dsp_flags": alt[...,:n]=np.nan_to_num((raw-mean)/scale,nan=0).clip(-10,10)
    alt[...,3:3+n]=~np.isfinite(raw)
    return (*data[:5],torch.as_tensor(alt,device=data[0].device),data[-1])


def main():
    setup_dirs()
    device=setup()
    early_file=RANGE_EVID/"historical.pt"
    assert ar.digest(early_file)==json.loads((RANGE_EVID/"historical.json").read_text())["checkpoint"]
    cp=torch.load(early_file,map_location="cpu",weights_only=True)
    assert cp["train_end_exclusive"]==ar.DEV<ar.JUNE
    with np.load(OUT/"panel.npz") as packed:panel={k:packed[k] for k in packed.files}
    optional=causal(panel["idx"])
    data=data_inputs(panel,cp,device,optional)
    ev=np.flatnonzero(panel["section"]>=2)
    membership=panel["section"][ev]
    t=panel["t"][ev]
    scheduled=panel["mask"][ev]&panel["mature"][ev,None,:]
    scores=[]; policies=[]; ledgers=[]; calibration=[]; fits=[]; daily=[]; aux=[]; prediction_receipts={}
    export=[]

    def assess(name,values,stats=None,cal=True,dev_only=False):
        sub=ev[membership==2] if dev_only else ev
        sections=panel["section"][sub]
        current=panel["t"][sub]
        where=panel["mask"][sub]&panel["mature"][sub,None,:]
        p=OUT/(name+"-predictions.npy")
        np.save(p,values)
        prediction_receipts.update(hashes([p]))
        dev_choice=freeze(current,sections==2,where,values,name,"all",0)
        ret, _=account(dev_choice,panel,"dev","base",CUTS[2],CUTS[3])
        known=np.isfinite(panel["target"][sub])&where[...,None]&(sections==2)[:,None,None,None]
        err=float(np.mean((values[known]-panel["target"][sub][known])**2)) if cal else np.nan
        if stats and name.startswith(("J0-","J1-")) and stats["optional"]=="base" and stats["arm"] in ("J0","J1"):
            export.append((ret["net"],-err,name))
        # Fixed development quantile gives a participation comparison even when all means are negative.
        flat=np.where(where[...,None],values,-np.inf).reshape(len(sub),-1)
        d=np.max(flat[sections==2],axis=1)
        d=d[np.isfinite(d)]
        quantile=float(np.quantile(d,.95)) if len(d) else np.inf
        bins=np.quantile(values[known],np.linspace(0,1,11))[1:-1] if cal else []
        for k in (range(2,3) if dev_only else range(2,5)):
            part=PARTS[k]; z=sections==k
            targets=panel["target"][sub[z]];raw=values[z];valid=np.isfinite(targets)&where[z,...,None]
            if cal:
                error=raw[valid]-targets[valid]
                scores.append(dict(model=name,period=part,n=len(error),mse=np.mean(error**2),mae=np.mean(np.abs(error)),
                                   forecast_mean=raw[valid].mean(),target_mean=targets[valid].mean()))
                bucket=np.searchsorted(bins,raw[valid],side="right")
                for j in np.unique(bucket):
                    use=bucket==j
                    calibration.append(dict(model=name,period=part,bin=j,n=use.sum(),predicted=raw[valid][use].mean(),
                                            actual=targets[valid][use].mean()))
            for rule in ("all","matched_dev","5","10","15","30") if (cal and not dev_only) else ("all",):
                orders=freeze(current,z,where,values,name,rule,quantile if rule=="matched_dev" else 0)
                for sc in ("base","zero","fee","stress5","delay10","certifiable_strict","short_reserve") if rule=="all" and k>2 else ("base",):
                    sensitivity=sc=="short_reserve"
                    r, ledger=account(orders,panel,part,"base" if sensitivity else sc,CUTS[k],CUTS[k+1],keep_unknown=not sensitivity)
                    policy=dict(model=name,period=part,policy=rule,scheduled=z.sum(),eligible_actions=2*where[z].sum(),
                                net_per_clock=r["net"]/z.sum())
                    policies.append(r|policy|dict(scenario=sc))
                    if len(ledger):
                        l=ledger.assign(model=name,period=part,policy=rule,scenario=sc)
                        ledgers.append(l)
                    if sc=="base" and rule=="all":
                        days=np.arange(CUTS[k]//(1440*ar.MIN),(CUTS[k+1]-1)//(1440*ar.MIN)+1)
                        cash=ledger.net.groupby(ledger.origin//(1440*ar.MIN)).sum().reindex(days,fill_value=0)
                        daily.extend(dict(model=name,period=part,day=day,net=v) for day,v in cash.items())

    assess("cash",np.full((*scheduled.shape,2),-1e6,np.float32),cal=False)
    for arm,p in controls(panel,optional,ev):
        assess(arm,p)
    configs=[(a,17,"base") for a in ("C2","F1","F2","F3","J0","J1","J1-det")]
    configs.extend((a,seed,"base") for seed in (29,43) for a in ("C2","J0","J1"))
    configs.extend(("J1",17,k) for k in ("timing","size","rv","dsp_flags","dsp_values","no_peer"))
    for arm,seed,k in configs:
        cur=optional_data(data,optional,k,panel["section"]==1)
        rec=fit(arm,seed,cp,panel,cur,optional=k)
        fits.append(rec)
        learned=torch.load(OUT/(rec["tag"]+".pt"),map_location="cpu",weights_only=True)
        net=Payoff(arm,k).to(device)
        net.load_state_dict(learned["weights"])
        rows=ev if k=="base" else ev[membership==2]
        p,m,s=infer(net,cur,rows)
        assess(rec["tag"],p,rec,dev_only=k!="base")
        if k=="base" and arm in ("J1","J0","F3") and seed==17:
            for i,section in enumerate(PARTS[2:],2):
                use=panel["section"][rows]==i
                for j,h in enumerate(HORIZONS):
                    v=panel["move"][rows[use],:,j];side=panel["side"][rows[use],:,j]
                    known=v>=0;sm=side>=0
                    aux.append(dict(model=rec["tag"],period=section,horizon=h,move_n=known.sum(),
                          move_brier=np.mean((m[use,:,j][known]-v[known])**2),side_n=sm.sum(),
                          side_brier=np.mean((s[use,:,j][sm]-side[sm])**2)))
    selected=max(export)[-1]
    payload=torch.load(OUT/(selected+".pt"),map_location="cpu",weights_only=True)
    initializer=torch.load(ROOT/"reports/dsp-per-coin-warnings/evidence/per-coin.pt",map_location="cpu",weights_only=True)
    payload["normalization"]={k:initializer[k] for k in ("mean","sd")}
    payload["source_revision"]="6b7b815390d41674aa00f03a4c662b0390eaba66"
    payload["context_columns"]=["signed_1","signed_lag","signed_5","signed_15","range","abs_5","abs_15","abs_60"]
    torch.save(payload,EVID/"movement-to-payoff.pt")
    ar.savej(EVID/"training.json",dict(device=str(device),torch=torch.__version__,cuda=torch.version.cuda,fits=fits,export=selected,
            inputs=hashes([early_file,OUT/"panel.npz"]),predictions=prediction_receipts,
            model=ar.digest(EVID/"movement-to-payoff.pt")))
    for file,rows in (("payoff-scores",scores),("economic-scorecard",policies),("payoff-calibration",calibration),
                      ("daily-pnl",daily),("auxiliary-calibration",aux)):
        pd.DataFrame(rows).to_csv(EVID/(file+".csv"),index=False)
    orders=pd.concat(ledgers,ignore_index=True) if ledgers else pd.DataFrame()
    orders.to_parquet(OUT/"portfolio.parquet",index=False)
    d=pd.DataFrame(daily)
    rows=[]
    for seed in (17,29,43):
        for period in ("early","late"):
            z=d[d.period==period].pivot(index="day",columns="model",values="net")
            delta=z[f"J1-{seed}-base"]-z[f"J0-{seed}-base"]
            low,high=block_interval(delta)
            rows.append(dict(seed=seed,period=period,identified_j1_minus_j0=delta.sum(),lo7=low,hi7=high))
    pd.DataFrame(rows).to_csv(EVID/"paired-blocks.csv",index=False)
    print(pd.DataFrame(policies).query("policy=='all' and scenario=='base' and period!='dev'")[["model","period","orders","priced","unknown","net"]].to_string(index=False),flush=True)


if __name__=="__main__":
    main()
