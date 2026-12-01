"""Independent accounting and archived evidence inventory, with immutable source pointers."""
from shared import *
import duckdb,pandas as pd
def main():
    con=duckdb.connect(str(W/'execution/account-v2.duckdb'),read_only=True)
    t=pd.read_csv(E/'reconciled-141-trades.csv')
    g=t.side*t.entry_notional*(t.exit_price/t.entry_price-1);turn=t.entry_notional*(1+t.exit_price/t.entry_price)
    signed=np.sign(t.side)*np.log(t.exit_price/t.entry_price)*10000
    np.testing.assert_allclose(signed,t.signed_log_bps);np.testing.assert_allclose(g,t.gross_pnl)
    np.testing.assert_allclose(g-turn*.0014,t.net_pnl)
    checks=con.execute("""SELECT count(*) AS rows,count_if(reason='scored' AND (entry_time//3600000<>exit_time//3600000 OR funding<>0)) AS funding_errors,
      max(abs(gross_pnl-side*quantity*(exit_price-entry_price))) gross_error,
      max(abs(net_pnl-(gross_pnl-fees-slippage+funding))) net_error FROM trade_ledger""").fetchone()
    assert checks[1]==0 and max(checks[2:])<1e-8
    groups=con.execute("""SELECT stage,lag,cost,shifted,count(*) n,bit_xor(hash(origin,coin)) digest FROM trade_ledger
        WHERE scenario='fixed-submissions' AND common_submit GROUP BY ALL""").df()
    assert (groups.groupby('stage').digest.nunique()==1).all()
    groups.to_csv(E/'paired-submissions.csv',index=False)
    opp=con.execute("""SELECT stage,model,lag,cost,nominal,count(*) scheduled,count_if(active) active,
        count_if(signal) signal_at_origin,count_if(signal AND entry_price IS NULL) missing_entry_among_all_signals,
        count_if(signal AND NOT legacy_set) signals_excluded_by_legacy_future_or_calendar,
        count_if(signal AND exit_price IS NULL) all_signals_missing_exit,count_if(signal AND past_capacity IS NULL) signals_without_pretrade_capacity
        FROM trade_ledger WHERE scenario='historical-combined' GROUP BY ALL""").df()
    opp.to_csv(E/'opportunity-audit.csv',index=False)
    n=len(t);source=ROOT/'research/dsp/examples/zip_extension'
    bridge=dict(trades=n,mean_net_signed_log_bps=(signed-28).mean(),linear_interpretation_of_log_mean_dollars=(signed-28).sum()/100,
        old_exp_net_signed_log_dollars=(100*np.expm1((signed-28)/10000)).sum(),gross_linear_usd=g.sum(),
        flat_entry_notional_cost_net_usd=(g-100*.0028).sum(),fees_usd=(.00045*turn).sum(),slippage_usd=(.00095*turn).sum(),funding_usd=0,net_usd=t.net_pnl.sum(),
        net_arithmetic_bps=t.net_arithmetic_bps.mean(),by_side=json.loads(t.groupby('side').agg(trades=('side','count'),gross=('gross_pnl','sum'),net=('net_pnl','sum')).to_json(orient='index')),all_ledger_rows=checks[0],bad_funding_rows=checks[1],archive_sources={n:sha(source/n) for n in ('register.py','recurrent.py','features.py','stack.py','paths.py','economic.py','calibrate.py','score.py','check_scores.py','neural_null.py','null_power.py','search_controls.py','seal.py')})
    write(E/'cash-bridge.json',bridge)
    # Verify original November economic claims against their actual saved summaries.
    old=read(F/'protocol.json');inputs={}
    for folder,key in [('frozen','hashes'),('software','software')]:
        for f,h in old[key].items():assert sha(F/folder/f)==h
    paths={'original_commitment':F/'protocol.json','original_run_registration':F/'registration.json','original_economic_table':Z/'results/execution-diagnostic.csv','signed_and_size_daily':Z/'results/daily.csv','barrier_daily':Z/'path-risk/daily.csv','barrier_labels':Z/'path-risk/outcomes.npz','conditional_null':Z/'results/full-family-reselection.csv','neural_null':Z/'results/neural-null.csv','linear_null':Z/'results/null-power.csv','histogram_null':Z/'shift-null.csv','fit_dates':P/'splits.json','index':P/'indices.npz','previous_manifest':Z/'manifest.json','book_clock':Z/'books/protocol.json','news_clock':Z/'news/protocol.json','corrected_candles':H/'november-gap/boundary/dataset/bars.parquet','strict_archive_forecasts':H/'november-gap/strict/forecasts.npz','corrected_original_forecasts':H/'november-gap/boundary/forecasts.npz','research_ledger_at_addendum':H/'full-history/research-ledger.jsonl'}
    for path in sorted((W/'frozen').glob('*')):paths['new_frozen_'+path.name]=path
    for path in sorted((W/'execution').glob('*')):paths['reconciled_'+path.name]=path
    for path in sorted((W/'pilot').glob('*')):paths['pilot_'+path.name]=path
    for path in sorted(W.glob('barrier-replay*')):paths[path.stem]=path
    write(E/'artifact-index.json',{k:dict(path=str(v.relative_to(ROOT)),bytes=v.stat().st_size,sha256=sha(v)) for k,v in paths.items()})
if __name__=='__main__':main()

