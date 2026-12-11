"""Reconcile exact millisecond ties at the neural policies' selected actions."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from shared import ar, OUT, EVID, HORIZONS, setup_dirs, hashes, block_interval
from economics import windows, prints, paired, print_extract
from payoff_eval import account
from panel import CUTS


def main(benchmarks=False):
    setup_dirs()
    exp=json.loads((EVID/"training.json").read_text())["export"]
    models=["linear","signed_gross_linear"] if benchmarks else list(dict.fromkeys(["J0-17-base","J1-17-base",exp]))
    key="strict-linear" if benchmarks else "strict-endpoint"
    f=pd.read_parquet(OUT/"portfolio.parquet")
    orders=f[(f.model.isin(models))&(f.period.isin(["early","late"]))&(f.policy=="all")&(f.scenario=="base")].copy()
    print("Strict endpoints to audit:",len(orders),"orders across",orders.origin.nunique(),"clocks",flush=True)
    if len(orders):
        requests=pd.concat([orders[["origin","coin"]].assign(minute=orders.origin),
                            orders[["origin","coin"]].assign(minute=orders.origin+orders.horizon*ar.MIN)])
        requests["symbol"]=np.array(ar.COINS)[requests.coin]
        requests["bucket"]=requests.minute//(5*ar.MIN)*(5*ar.MIN)
        requests["date"]=pd.to_datetime(requests.bucket,unit="ms",utc=True).dt.strftime("%Y-%m-%d")
        window=requests[["date","bucket","symbol"]].drop_duplicates().sort_values(["date","bucket","symbol"])
        days=dict(tuple(window.groupby("date",sort=True)))
        cache=OUT/"strict-trade-minutes";cache.mkdir(exist_ok=True)
        prints.CACHE=print_extract.CACHE=cache
        catalog=print_extract.read_catalog()
        with ThreadPoolExecutor(max_workers=3) as pool:
            for i,(date,state) in enumerate(pool.map(print_extract.extract_day,[(d,k,catalog.get(d)) for d,k in days.items()]),1):
                if i%10==0 or i==len(days):print("Verified exact trade archive",i,"/",len(days),date,state,flush=True)
        book=paired.prepare(int(requests.minute.min())-60*ar.MIN,int(requests.minute.max()+ar.MIN))
        arc=prints.Archive(days,book)
    receipts=[]
    accounts=[]
    decision_ledgers=[]
    for model in models:
        for index,period in ((3,"early"),(4,"late")):
            d=orders[(orders.model==model)&(orders.period==period)].sort_values("origin")
            panel=dict(t=d.origin.to_numpy().astype("int64"))
            n=len(d);shape=(n,len(ar.COINS))
            for col in ("entry","entry_ms","slow","slow_ms"):
                panel[col]=np.full(shape,np.nan)
            for col in ("exit","exit_ms","factor","factor10"):
                panel[col]=np.full((*shape,4),np.nan)
            panel["cancel"]=np.zeros(shape,bool)
            for i,r in enumerate(d.itertuples(index=False)):
                begins=int(r.origin);x=begins+r.horizon*ar.MIN
                coin=ar.COINS[r.coin];h=HORIZONS.index(r.horizon)
                s1,a=paired.before_boundary(arc,coin,begins+2000,begins+ar.MIN,CUTS[index+1])
                panel["cancel"][i,r.coin]=s1=="none"
                s2,b=paired.before_boundary(arc,coin,x,x+ar.MIN,CUTS[index+1])
                s10,slow=paired.before_boundary(arc,coin,begins+10000,begins+ar.MIN,CUTS[index+1])
                status=s1+"_entry" if s1!="event" else s2+"_exit"
                if a and b:
                    ta,pa,*_=a;tb,pb,*_=b
                    factor,_=book.funding_factor(coin,ta,tb)
                    status="unique" if np.isfinite(factor) else "unknown_funding"
                    if np.isfinite(r.entry+r.exit):
                        np.testing.assert_allclose([r.entry,r.exit],[pa,pb],atol=1e-10)
                    panel["entry"][i,r.coin]=pa;panel["entry_ms"][i,r.coin]=ta
                    panel["exit"][i,r.coin,h]=pb;panel["exit_ms"][i,r.coin,h]=tb;panel["factor"][i,r.coin,h]=factor
                if slow and b:
                    ta,pa,*_=slow;tb,pb,*_=b
                    factor,_=book.funding_factor(coin,ta,tb)
                    panel["slow"][i,r.coin]=pa;panel["slow_ms"][i,r.coin]=ta
                    panel["exit"][i,r.coin,h]=pb;panel["exit_ms"][i,r.coin,h]=tb;panel["factor10"][i,r.coin,h]=factor
                receipts.append(dict(period=period,model=model,origin=begins,coin=coin,horizon=r.horizon,status=status,
                                     slow_entry_status=s10))
            chosen=d.assign(h=d.horizon.map({h:i for i,h in enumerate(HORIZONS)}),
                            side=d.side.map({"long":0,"short":1}),score=d.predicted_bp)
            for scenario in ("base","stress5","delay10") if benchmarks else ("base",):
                for keep in (True,False) if benchmarks else (True,):
                    row,ledger=account(chosen,panel,period,scenario,CUTS[index],CUTS[index+1],keep_unknown=keep)
                    reserve="period_end" if keep else "execution_window"
                    day=1440*ar.MIN
                    calendar=np.arange(CUTS[index]//day,(CUTS[index+1]-1)//day+1)
                    pnl=ledger.net.groupby(ledger.origin//day).sum().reindex(calendar,fill_value=0)
                    low,high=block_interval(pnl)
                    accounts.append(dict(model=model,period=period,reserve=reserve,lo7=low,hi7=high,**row))
                    decision_ledgers.append(ledger.assign(model=model,period=period,scenario=scenario,reserve=reserve))
    status=EVID/(key+"-status.csv")
    cash=EVID/(key+"-accounts.csv")
    pd.DataFrame(receipts,columns=["period","model","origin","coin","horizon","status","slow_entry_status"]).to_csv(status,index=False)
    pd.DataFrame(accounts).to_csv(cash,index=False)
    trade_path=OUT/(key+"-orders.parquet")
    pd.concat(decision_ledgers,ignore_index=True).to_parquet(trade_path,index=False)
    ar.savej(EVID/(key+"-provenance.json"),dict(native=arc.digests if len(orders) else {},outputs=hashes([status,cash,trade_path])))
    print(pd.DataFrame(accounts)[["model","period","orders","priced","unknown","net"]].to_string(index=False),flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--benchmarks",action="store_true",help="Audit the two observed linear policies.")
    main(cli.parse_args().benchmarks)
