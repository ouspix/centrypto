"""Summarize comparable evidence and use fixed rules for decision examples."""
import json

import numpy as np
import pandas as pd

from shared import ROOT, ar, OUT, EVID, HORIZONS, block_interval, setup_dirs
from panel import PARTS


def original_signed():
    root=ROOT/"reports/dsp-warning-backtest/evidence"
    tape=ar.RT/"warning-backtest/trades-tick.parquet"
    published=json.loads((root/"ledger-hashes.json").read_text())
    assert ar.digest(tape)==published[str(tape.relative_to(ROOT))]
    f=pd.read_parquet(tape)
    if "net" not in f:
        raise ValueError(f"Original signed ledger lacks net; fields={list(f.columns)}")
    rows=[]
    for (panel,stage),d in f.groupby(["panel","stage"]):
        for label,g in (("all",d),("stronger_half",d[d.stronger])):
            rows.append(dict(schedule=panel,period=stage,arm=label,orders=len(g),priced=g.net.notna().sum(),
                             net_1000usdc=g.net.sum(),cash=0.))
    pd.DataFrame(rows).to_csv(EVID/"original-signed-bridge.csv",index=False)
    sc=pd.read_csv(ROOT/"reports/dsp-joint-net-return/evidence/original-reproduction.csv")
    tick=sc[(sc.execution=="tick")&(sc.stage=="all")&(sc.policy=="all")]
    for r in tick.itertuples():
        present=f[f.panel==r.panel]
        assert len(present)==r.alerts
        np.testing.assert_allclose(present.net.sum(),r.net,atol=.01)


def main():
    setup_dirs()
    original_signed()
    train=json.loads((EVID/"training.json").read_text()); name=train["export"]
    with np.load(OUT/"panel.npz") as raw:
        panel={k:raw[k] for k in ("t","section","target","mask","width")}
    df=pd.read_parquet(OUT/"portfolio.parquet")
    daily=pd.read_csv(EVID/"daily-pnl.csv")
    intervals=[]
    outer=daily[daily.period.isin(["early","late"])]
    for (model,period),g in outer.groupby(["model","period"]):
        low,high=block_interval(g.sort_values("day").net)
        intervals.append(dict(model=model,period=period,identified_net_vs_cash=g.net.sum(),lo7=low,hi7=high))
    pd.DataFrame(intervals).to_csv(EVID/"policy-blocks.csv",index=False)
    groups=[]
    traces=[]
    selected=df[(df.model==name)&(df.scenario=="base")&(df.policy=="all")&df.period.isin(["early","late"])]
    for outcome,sub in (("win",selected[selected.net>0]),("loss",selected[selected.net<0])):
        if len(sub): traces.append(sub.sort_values("origin").iloc[0].to_dict()|dict(example=outcome))
    linear=df[(df.model=="linear")&(df.scenario=="base")&(df.policy=="all")&df.period.isin(["early","late"])]
    for outcome,sub in (("linear_archive_order_win",linear[linear.net>0]),("linear_archive_order_loss",linear[linear.net<0])):
        if len(sub): traces.append(sub.sort_values("origin").iloc[0].to_dict()|dict(example=outcome))
    if len(df):
        details=df.assign(priced=df.status.eq("priced"),unknown=df.status.eq("unknown"))
        detail=details.groupby(["model","period","policy","scenario","coin","horizon"]).agg(
            submitted=("status","size"),priced=("priced","sum"),unknown=("unknown","sum"),net=("net","sum"))
        detail.to_csv(EVID/"economic-by-coin-horizon.csv")
    after=panel["section"]>=2
    names=("J0-17-base","J1-17-base",name)
    for model in dict.fromkeys(names):
        v=np.load(OUT/(model+"-predictions.npy"))
        train_mask=(panel["section"]==2)
        cuts=[np.nanmedian(panel["width"][train_mask,:,j]) for j in range(len(HORIZONS))]
        for k,period in ((3,"early"),(4,"late")):
            take=panel["section"]==k
            actual=panel["target"][take];pred=v[panel["section"][after]==k]
            where=panel["mask"][take];known=np.isfinite(actual)&where[...,None]
            widths=panel["width"][take]
            choose=np.where(where[...,None],pred,-np.inf).reshape(len(actual),-1)
            maximum=choose.max(1); ix=choose.argmax(1)
            rows=np.arange(len(actual))
            realized=actual[rows,ix//8,(ix//2)%4,ix%2]
            keep=np.isfinite(maximum)&np.isfinite(realized)
            if keep.any():
                groups.append(dict(model=model,period=period,cohort="top_available_call",n=keep.sum(),
                                   predicted_bp=maximum[keep].mean(),net_bp=realized[keep].mean(),
                                   mse=np.mean((maximum[keep]-realized[keep])**2)))
            if model==name and not any(r.get("example")=="abstention" for r in traces):
                pick=np.flatnonzero(keep&(maximum<=0))
                if len(pick):
                    i=pick[0]
                    traces.append(dict(model=model,period=period,origin=panel["t"][take][i],coin=ix[i]//8,
                                       horizon=HORIZONS[(ix[i]//2)%4],side=("long","short")[ix[i]%2],
                                       predicted_bp=maximum[i],counterfactual_ticket_bp=realized[i],example="abstention"))
            core=np.isin(np.arange(len(ar.COINS)),[ar.COINS.index(c) for c in ("BTC","ETH","SOL","XRP")])
            for label,m in [("core",core[None,:,None]),("other",~core[None,:,None]),
                            ("lower_width",widths<cuts),("upper_width",widths>=cuts),
                            *((symbol,np.arange(len(ar.COINS))[None,:,None]==i) for i,symbol in enumerate(ar.COINS))]:
                subset=known&m[...,None]
                if subset.any():
                    groups.append(dict(model=model,period=period,cohort=label,n=subset.sum(),
                                       predicted_bp=pred[subset].mean(),net_bp=actual[subset].mean(),
                                       mse=np.mean((pred[subset]-actual[subset])**2)))
    pd.DataFrame(groups).to_csv(EVID/"economic-subgroups.csv",index=False)
    pd.DataFrame(traces).to_csv(EVID/"decision-traces.csv",index=False)
    print(pd.DataFrame(traces).reindex(columns=["example","period","coin","horizon","net","predicted_bp"]).to_string(index=False),flush=True)


if __name__=="__main__":
    main()
