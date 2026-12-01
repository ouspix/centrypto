from shared import *
import pandas as pd
def compare(frame):
    """Fixed simultaneous capital envelope; realized equity indexed to exit, no reinvestment."""
    if frame.empty:return {}
    results={}
    for arm,data in frame.groupby('arm'):
        cash=data.groupby('origin').net.sum().sort_index()
        gross=data.groupby('origin').notional.sum()
        assert gross.max()<=1400.00001
        equity=np.r_[0.,cash.cumsum().to_numpy()]
        day=cash.groupby(cash.index//DAY).sum()
        results[arm]=dict(scored_entries=int((data.notional>0).sum()),opportunities=len(data),net_usd=cash.sum(),entry_exposure=data.notional.sum(),turnover=data.turnover.sum(),
            peak_concurrent_notional=gross.max(),max_drawdown_usd=float((np.maximum.accumulate(equity)-equity).max()),
            daily_downside_rms_usd=float(np.sqrt((day.clip(upper=0)**2).mean())),forecast_risk_budget_usd=float((data.notional*data.base_q80/10000).sum()))
    target=results['candidate']['entry_exposure']
    for k,item in results.items():
        factor=target/item['entry_exposure'] if item['entry_exposure'] else 0
        item['net_at_candidate_exposure']=item['net_usd']*factor
        item['turnover_at_candidate_exposure']=item['turnover']*factor
    return results
def historical():
    from minutes import MinuteTape
    from account import money,crosses_funding
    p=Panel.load(Z/'panel');s=splits();cal=dict(np.load(W/'frozen/calibration.npz'));tape=MinuteTape(p);results={}
    for st in ('discovery','confirmation','reserve'):
        r=s[st];o=p.times[r]-1000;current=prior_forecasts(st)
        sig=p.active[r]&(abs(current['ret'][:,:,1])>14);ti,ai=np.nonzero(sig);t=o[ti];side=np.sign(current['ret'][ti,ai,1]);prev=tape.ix(t-MIN)
        cap=.01*tape.close[prev,ai]*tape.volume[prev,ai]
        eligible=(cap>=100)&(tape.available_at[prev,ai]<=t+1000)&~crosses_funding(t+MIN,t+STEP)
        entry=tape.open[tape.ix(t+MIN),ai];end=tape.close[tape.ix(t+4*MIN),ai];ok=eligible&np.isfinite(entry)&np.isfinite(end)
        arms={};qbase=current['risk'][ti,ai,1]
        for k,name in [('existing','current'),('vol','recent-volatility'),('candidate','stack-filtered-gru')]:
            with np.load(Z/'predictions'/name/f'{st}.npz') as z:q=z['risk'][ti,ai,1]
            arms[k]=np.where(q>=cal['cut_'+k][ai],50.,100.)
        arms.update(original=np.full(len(t),100.),constant=np.full(len(t),100*float(cal['exposure'])),cash=np.zeros(len(t)))
        rows=[]
        for k,n in arms.items():
            qty,g,fee,slip,net=money(side[ok],entry[ok],end[ok],n[ok],14)
            rows.append(pd.DataFrame(dict(arm=k,origin=t[ok],notional=n[ok],net=net,turnover=qty*(entry[ok]+end[ok]),base_q80=qbase[ok])))
        results[st]=dict(signals=len(t),submitted=int(eligible.sum()),missing_entry=int((eligible&~np.isfinite(entry)).sum()),missing_exit=int((eligible&np.isfinite(entry)&~np.isfinite(end)).sum()),arms=compare(pd.concat(rows)))
    write(E/'risk-policy-historical.json',results)
if __name__=='__main__':historical()

