from shared import *
from minutes import MinuteTape
from account import exits
import duckdb,pandas as pd
def main():
    p=Panel.load(Z/'panel');tape=MinuteTape(p);ss=splits();w=W/'execution';db=w/'account-v2.duckdb'
    if db.exists():raise FileExistsError(db)
    con=duckdb.connect(str(db),config={'threads':4,'memory_limit':'3GB'})
    for st in ('confirmation','reserve'):
        r=ss[st];t=p.times[r]-1000;ii,aa=np.indices((len(r),len(p.asset_ids)));v=lambda x:np.broadcast_to(x,ii.shape).ravel()
        d=dict(stage=st,origin=v(t[:,None]),coin=v(np.array(p.asset_ids)[None,:]),active=p.active[r].ravel(),mature=mask(p,r,st).ravel())
        def grid(k,minute):
            return getattr(tape,k)[tape.ix(t+minute*MIN)].ravel()
        for j in (1,2):
            d['entry'+str(j)]=grid('open',j);d['liquidity'+str(j)]=grid('volume',j)*grid('open',j)
        for j in (0,1,2):d['exit'+str(j)]=grid('close',4+j)
        d['past_capacity']=np.where(grid('available_at',-1)<=d['origin']+1000,.01*grid('volume',-1)*grid('close',-1),np.nan)
        d['five']=np.logical_and.reduce([np.isfinite(grid('close',j)) for j in range(5)])
        d['minute_receipt']=np.maximum.reduce([grid('available_at',j) for j in range(5)])
        d['cut']=read(P/'splits.json')['partitions'][st]['end_ms']
        for name in ('current','current-static','stack-diverse','stack-tree','stack-filtered-gru','recent-volatility'):
            with np.load(Z/'predictions'/name/f'{st}.npz') as z:d[name]=z['ret'][:,:,1].ravel().astype(float)
        d['cash']=np.zeros(len(ii.ravel()));d['always-long']=np.full(len(ii.ravel()),1000.)
        d['momentum']=np.where(p.observed[r,:,0],p.values[r,:,0]*10000,0).ravel()
        frame=pd.DataFrame(d)
        if st=='confirmation':con.execute('CREATE TABLE decisions AS SELECT * FROM frame')
        else:con.execute('INSERT INTO decisions SELECT * FROM frame')
    bars=str(H/'november-gap/boundary/dataset/bars.parquet')
    con.execute('CREATE TABLE canonical AS SELECT instrument_id AS coin,timestamp AS origin,close,available_at FROM read_parquet(?)',[bars])
    names=['current','current-static','stack-diverse','stack-tree','stack-filtered-gru','recent-volatility','momentum','cash','always-long']
    cfg=[]
    for n in names:
        for lag,cost in [(1,14),(2,28)]:
            for size in (100,1000,10000):cfg.append(('historical-combined',n,lag,cost,size,False,cost))
    for lag in (1,2):
        for cost in (14,28):
            for shift in (False,True):cfg.append(('fixed-submissions','current-static',lag,cost,100,shift,14))
    params=pd.DataFrame(cfg,columns=['scenario','model','lag','cost','nominal','shifted','signal_cut'])
    con.execute('CREATE TABLE policies AS SELECT * FROM params')
    med='CASE model '+' '.join("WHEN '"+n+"' THEN d.\""+n+'\"' for n in names)+' END'
    con.execute(f"""CREATE VIEW trade_ledger AS WITH origins AS (
        SELECT d.stage,d.origin,d.coin,policies.*,d.active,d.mature,d.past_capacity,{med} AS median,
        d.origin+1000 AS signal_available_ms,d.origin+lag*60000 AS entry_time,
        d.origin+300000+CASE WHEN shifted THEN lag*60000 ELSE 0 END AS exit_time,
        CASE WHEN lag=1 THEN d.entry1 ELSE d.entry2 END AS entry_price,
        CASE WHEN NOT shifted THEN d.exit0 WHEN lag=1 THEN d.exit1 ELSE d.exit2 END AS exit_price,
        CASE WHEN lag=1 THEN d.liquidity1 ELSE d.liquidity2 END AS entry_minute_turnover,
        coalesce(d.mature AND d.five AND d.exit0=c.close AND greatest(d.minute_receipt,c.available_at)<d.cut AND (d.origin+300000)%3600000<>0,false) AS legacy_set
        FROM decisions d CROSS JOIN policies LEFT JOIN canonical c USING(origin,coin)),
    subs AS (SELECT *,sign(median) AS side,active AND abs(median)>signal_cut AS signal,
        -- A single immutable common submission tape excludes hour crossings for every factorial arm.
        active AND abs(median)>signal_cut AND (origin+420000)//3600000=origin//3600000 AND past_capacity>=nominal AS common_submit
        FROM origins),
    states AS (SELECT *,CASE WHEN NOT active THEN 'inactive_or_missing_origin'
         WHEN abs(median)<=signal_cut THEN 'no_signal'
         WHEN scenario='historical-combined' AND NOT legacy_set THEN 'legacy_future_path_or_funding_exclusion'
         WHEN scenario='fixed-submissions' AND (origin+420000)//3600000<>origin//3600000 THEN 'scheduled_funding_boundary'
         WHEN scenario='fixed-submissions' AND past_capacity IS NULL THEN 'missing_predecision_capacity'
         WHEN scenario='fixed-submissions' AND NOT common_submit THEN 'predecision_participation_cap'
         WHEN entry_price IS NULL THEN 'missing_entry'
         WHEN scenario='historical-combined' AND nominal>.01*entry_minute_turnover THEN 'legacy_post_entry_volume_cap'
         WHEN exit_price IS NULL THEN 'missing_exit_after_entry' ELSE 'scored' END AS reason FROM subs),
    fills AS (SELECT *,CASE WHEN reason IN ('scored','missing_exit_after_entry') THEN nominal/entry_price END AS quantity FROM states),
    cashflows AS (SELECT *,quantity*entry_price AS entry_notional,side*quantity*(exit_price-entry_price) AS gross_pnl,
        quantity*(entry_price+exit_price)*.00045 AS fees,quantity*(entry_price+exit_price)*(cost/2.-4.5)*.0001 AS slippage,
        CASE WHEN quantity IS NOT NULL THEN 0. END AS funding,
        CASE WHEN reason='scored' THEN side*ln(exit_price/entry_price)*10000 END AS signed_log_bps FROM fills)
    SELECT *,gross_pnl-fees-slippage+funding AS net_pnl,10000*(gross_pnl-fees-slippage+funding)/entry_notional AS net_arithmetic_bps FROM cashflows""")
    # Keep one physical funding-free view of all historical populations; sums are independent trades.
    summary=con.execute("""SELECT stage,scenario,model,lag,cost,nominal,shifted,count(*) scheduled,count_if(active) active,
        count_if(signal) signal_before_outcomes,count_if(common_submit) common_submitted,
        count_if(legacy_set AND entry_price IS NOT NULL) old_opportunities,count_if(legacy_set AND abs(median)>signal_cut AND entry_price IS NOT NULL) old_signals,
        count_if(reason='scored') scored,count_if(reason='missing_entry') missing_entry,count_if(reason='missing_exit_after_entry') missing_exit,
        avg(signed_log_bps-cost) old_mean_net_log_bps,sum(nominal*(exp((signed_log_bps-cost)/10000)-1)) old_dollars,
        avg(net_arithmetic_bps) mean_net_arithmetic_bps,coalesce(sum(net_pnl),0) summed_net_pnl_usd,sum(gross_pnl) gross_usd,sum(fees) fees_usd,sum(slippage) slippage_usd
        FROM trade_ledger GROUP BY ALL ORDER BY stage,scenario,model,lag,cost,nominal,shifted""").df()
    old=pd.read_csv(Z/'results/execution-diagnostic.csv');a=summary[summary.scenario=='historical-combined'].merge(old,left_on=['stage','model','lag','cost','nominal'],right_on=['stage','model','entry_delay_minutes','roundtrip_bps','notional_usd'],validate='one_to_one')
    assert len(a)==108
    for new,prev in [('scored','participation_screen_pass'),('old_opportunities','opportunities'),('old_signals','signals'),('old_dollars','summed_paper_pnl_usd'),('old_mean_net_log_bps','net_bps_per_trade')]:
        np.testing.assert_allclose(a[new].fillna(0),a[prev].fillna(0),atol=1e-6,rtol=1e-10)
    np.testing.assert_allclose(summary.mean_net_arithmetic_bps.fillna(0)*summary.scored*summary.nominal/10000,summary.summed_net_pnl_usd,atol=1e-6)
    summary.to_csv(E/'execution-v2.csv',index=False)
    con.execute("COPY (SELECT stage,scenario,model,lag,cost,nominal,shifted,reason,count(*) AS n FROM trade_ledger GROUP BY ALL) TO ? (HEADER,DELIMITER ',')",[str(E/'execution-exclusions.csv')])
    sample=con.execute("""SELECT * FROM trade_ledger WHERE stage='reserve' AND scenario='historical-combined' AND model='current-static' AND lag=2 AND nominal=100 AND reason='scored' ORDER BY origin,coin""").df()
    sample.to_csv(E/'reconciled-141-trades.csv',index=False)
    con.close()
if __name__=='__main__':main()

