"""Fit follow/fade on a distinct, causal May displacement cohort."""
import json

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

from shared import ar, OUT, EVID, setup_dirs, hashes
from panel import MIN, payoff, prepare, factors, PARTS, CUTS


def build(panel, mark, book):
    rows=[]; states=[]
    all_times=panel["t"]
    causal_close=ar.read("close",ar.LATER)
    for coin_i,coin in enumerate(ar.COINS):
        source=book.bars[coin]
        for i in np.flatnonzero(panel["mask"][:,coin_i,0]&panel["mature"][:,0]):
            t=all_times[i]
            ix=(t-ar.MAY)//MIN
            start=mark["p2"][ix,coin_i]
            sigma=panel["width"][i,coin_i,0]/5
            state="unknown_entry"
            if np.isfinite(start):
                low=start*(1+.00025)*(1-sigma)
                high=start*(1-.00025)*(1+sigma)
                if low>=high:
                    state="overlapping"
                else:
                    for j in range(4):
                        b=(t-book.start)//MIN+j
                        lo,hi=source.low[b],source.high[b]
                        ready=source.available_at[b]
                        if not np.isfinite(lo+hi) or not 0<ready<=t+(j+1)*MIN+1000:
                            state="unknown_path";break
                        down,up=lo<=low,hi>=high
                        if up and down:
                            state="ambiguous";break
                        if not (up or down):
                            state="no_trigger";continue
                        # The opening bar can have crossed before the virtual fill. Without a verified
                        # post-fill OHLC path, this cohort drops that ambiguous trigger.
                        if j==0:
                            state="opening_bar_unresolved";break
                        side=1 if up else -1
                        latest=causal_close[ix+j,coin_i]
                        realized_hi,realized_lo=hi,lo
                        if not realized_lo<=latest<=realized_hi:
                            state="unreconciled_close";break
                        px=mark["p2"][ix+j+1,coin_i]
                        et=mark["t2"][ix+j+1,coin_i]
                        xp=mark["p0"][ix+5,coin_i]
                        xt=mark["t0"][ix+5,coin_i]
                        fund=book.funding_factor(coin,et,xt)[0] if np.isfinite(et+xt) else np.nan
                        y=payoff(np.array(px),np.array(xp),np.array(fund))[0]
                        # All predictors are formed at the bar that proves the crossing. Later prices are labels.
                        features=dict(offset=j+1,side=side,sigma_bp=1e4*sigma,
                                      signed_close_bp=1e4*side*(latest/start-1),range_bp=1e4*np.log(hi/lo))
                        state="priced" if np.isfinite(y).all() else "unresolved_execution"
                        rows.append(dict(period=PARTS[int(panel["section"][i])],origin=t,decision=t+(j+1)*MIN+1000,
                                         coin=coin_i,entry_ms=et,exit_ms=xt,status=state,
                                         follow=y[0 if side==1 else 1],fade=y[1 if side==1 else 0],**features))
                        break
            states.append((PARTS[int(panel["section"][i])],state))
    return pd.DataFrame(rows),pd.DataFrame(states,columns=["period","status"])


def main():
    setup_dirs()
    with np.load(OUT/"panel.npz") as f:panel={k:f[k] for k in ("t","section","mask","mature","width")}
    with np.load(OUT/"native-marks.npz") as f:mark={k:f[k] for k in ("p2","t2","p0","t0")}
    book=prepare(ar.MAY,ar.END-MIN)
    df,states=build(panel,mark,book)
    deadline=CUTS[1]
    train=(df.period=="may")&(df.status=="priced")&(df.exit_ms<deadline)
    cols=["coin","offset","side","sigma_bp","signed_close_bp","range_bp"]
    fit=Ridge(alpha=50.).fit(df.loc[train,cols],df.loc[train,["follow","fade"]])
    pred=fit.predict(df[cols])
    df["follow_score"]=pred[:,0];df["fade_score"]=pred[:,1]
    df["selected"]=np.where(pred.max(1)>0,np.where(pred.argmax(1)==0,"follow","fade"),"pass")
    df["selected_payoff_bp"]=np.select([df.selected.eq("follow"),df.selected.eq("fade")],[df.follow,df.fade],default=0.)
    df.to_parquet(OUT/"bar-continuation.parquet",index=False)
    rows=[]
    for period,g in df.groupby("period"):
        known=g.status.eq("priced")
        for action in ("follow","fade","selected_payoff_bp"):
            chosen=g.selected.ne("pass") if action=="selected_payoff_bp" else np.ones(len(g),dtype=bool)
            use=known&chosen
            rows.append(dict(period=period,policy=action,eligible=len(g),chosen=chosen.sum(),priced=use.sum(),
                             unknown=(chosen&~known).sum(),identified=g.loc[use,action].sum()/100,
                             net_bp=g.loc[use,action].mean()))
    pd.DataFrame(rows).to_csv(EVID/"bar-continuation.csv",index=False)
    states.groupby(["period","status"]).size().to_csv(EVID/"bar-continuation-coverage.csv")
    ar.savej(EVID/"bar-continuation.json",dict(train_may_compared=int(train.sum()),
             coefficient=fit.coef_.tolist(),intercept=fit.intercept_.tolist(),features=cols,
             output=hashes([OUT/"bar-continuation.parquet"])))
    print(pd.DataFrame(rows).to_string(index=False),flush=True)


if __name__=="__main__":
    main()
