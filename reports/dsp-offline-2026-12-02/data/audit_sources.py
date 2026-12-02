"""Read-only raw/normalized inventory, revisions and source-overlap reconciliation."""
import json
from pathlib import Path
import duckdb
import pandas as pd

from audit_history import CORE, OUT, REPORT, RT


def main():
    con=duckdb.connect(config={'threads':3,'memory_limit':'3GB'})
    rows=[]
    def profile(name, source, ident, event, available, value, cadence, clock, family="''", duration=0):
        instrument = ident if ident=='instrument_id' or ident=="'*'" else "'hyperliquid:mainnet:perp:'||"+ident
        query = f"""WITH src AS (
            SELECT {instrument} AS id,{family} AS feature,{event}::BIGINT event_time,
                   {available}::BIGINT av, row({value}) payload FROM read_parquet(?)
        ), version AS (
            SELECT id,feature,event_time,av,count(*) n,count(DISTINCT payload) payloads
            FROM src GROUP BY ALL
        ), keyed AS (
            SELECT id,feature,event_time,sum(n) n,count(*) vintages,
                count(*) FILTER(WHERE payloads>1) conflicted_clocks FROM version GROUP BY ALL
        ), totals AS (
            SELECT id,feature,min(event_time) first_event,max(event_time) last_event,
                sum(n) AS source_rows,count(*) AS event_keys,sum(n-1) AS repeated_rows,
                count(*) FILTER (WHERE vintages>1) AS multi_clock_keys,
                sum(conflicted_clocks) AS conflicting_same_clock_keys FROM keyed GROUP BY ALL
        ), changes AS (
            SELECT id,feature,count(*) FILTER(WHERE payload_versions>1) changed_payload_event_keys
            FROM (SELECT id,feature,event_time,count(DISTINCT payload) payload_versions FROM src GROUP BY ALL)
            GROUP BY id,feature
        ), clocks AS (
            SELECT id,feature,min(av) first_av,max(av) last_av,
                count(*) FILTER(WHERE av IS NULL) missing_av,
                quantile_cont(av-event_time-{duration},0.5) median_lag_ms,
                quantile_cont(av-event_time-{duration},0.95) p95_lag_ms,
                count(*) FILTER(WHERE av<event_time+{duration}) before_completed FROM src GROUP BY ALL
        ) SELECT * FROM totals JOIN clocks USING(id,feature) JOIN changes USING(id,feature) ORDER BY 1,2"""
        table = con.execute(query,[str(source)]).df()
        for col in ['first_event','last_event','first_av','last_av']:
            table[col]=pd.to_datetime(table[col],unit='ms',utc=True)
        table.insert(0,'dataset',name);table['cadence']=cadence;table['clock_provenance']=clock
        rows.append(table)
        print(name,len(table),flush=True)

    ohlcv='open,high,low,close,volume'
    core_clock='Archive assumed at close or captured eligible recorder clock; aggregate vintage only'
    profile('corrected 5m inputs',CORE/'bars.parquet','instrument_id','timestamp','available_at',ohlcv+',trade_count,taker_buy_volume',
            '5m',core_clock,duration=300000)
    profile('corrected 5m endpoint',CORE/'close_endpoints.parquet','instrument_id','closed_at','available_at','close',
            '5m','Final supplied endpoint vintage, mixed historical close assumption and recorded availability')
    profile('execution/minute tape',RT/'continuation-20261202/execution/minutes.parquet','instrument_id','timestamp','available_at',ohlcv,
            '1m','Mixed; November repaired minutes explicitly assigned close, even where an ex-post receipt exists',duration=60000)
    profile('normalized context',CORE/'observations.parquet','instrument_id','event_at','available_at','value',
            'feature-specific','See corresponding original source rows and dictionary',family='feature')
    profile('reconciled funding tape',RT/'crypto-roster-14/dataset/funding.parquet','instrument_id','timestamp','available_at','rate',
            'hourly','Retrospective settled exchange event plus one minute')
    stage=RT/'crypto-roster-14/staging'
    for name,clock in [('archive-candles','Retrospective minute close'),('public-candles','Retrospective minute close'),
          ('recent-observed','Greatest of exchange close, recorded_at and post-close received_at'),
          ('recent-canonical','Greatest of archived_at, received_at and close; canonical outcome source'),
          ('vps-outcome-additions','Retrospective close, older VPS canonical targets only')]:
        profile(name,stage/(name+'.parquet'),'instrument_id','timestamp','available_at',ohlcv,'1m',clock,duration=60000)
    profile('recorded derivatives',stage/'recorded-derivatives.parquet','instrument_id','event_at','available_at','value','irregular',
            'Measured collector receipt. Predicted funding exists in capture; omitted from corrected model registry.',family='feature')
    profile('taker-fill aggregate',RT/'five-minute-14/flow/*.parquet','coin','timestamp','timestamp+300000',
            'trade_count,traded_volume,taker_buy_volume','5m','Assumed close; retained grouped taker fills, no individual receipt',duration=300000)
    profile('top-20 grouped snapshots',RT/'zip-extension/books/orderbooks*.parquet','coin','t','t+60000',
            'spread_bps,top_depth,top_imbalance,depth,imbalance','at most one retained per 5m bucket per coin per daily file',
            'Block time +60s assumed. First decision from decision column; stale after ten minutes.')
    for source in ('vps','recorder'):
        path=RT/'november-gap/raw'/f'{source}-minutes.parquet'
        profile(source+' November recovery extract',path,'symbol','t','receipt','o,h,l,c,v','1m',
                'Retained receipt where present; provisional rows may predate close. Corroboration is ex post.',duration=60000)
    news=pd.read_csv(RT/'zip-extension/news/events.csv')
    event=pd.to_datetime(news.event_at,unit='ms',utc=True)
    availability=pd.to_datetime(news.available_at,unit='ms',utc=True)
    lag=news.available_at-news.event_at
    news_profile=dict(dataset='Federal Reserve headline releases',id='*',feature='release',first_event=event.min(),
        last_event=event.max(),source_rows=len(news),event_keys=news.event_id.nunique(),
        repeated_rows=news.event_id.duplicated().sum(),multi_clock_keys=(news.groupby('event_id').available_at.nunique()>1).sum(),
        conflicting_same_clock_keys=(news.groupby(['event_id','available_at']).text.nunique()>1).sum(),
        changed_payload_event_keys=(news.groupby('event_id').text.nunique()>1).sum(),first_av=availability.min(),
        last_av=availability.max(),missing_av=availability.isna().sum(),
        median_lag_ms=lag.median(),p95_lag_ms=lag.quantile(.95),before_completed=(lag<0).sum(),
        cadence='unscheduled release events keyed by release ID',clock_provenance='Archive publication as Eastern plus five minutes; encoding adds 1s')
    rows.append(pd.DataFrame([news_profile]))
    merged=pd.concat(rows,ignore_index=True)
    panel_ids=set(json.loads((RT/'zip-extension/panel/panel.json').read_text())['asset_ids'])
    merged['instrument_scope']=merged.id.map(lambda value: 'registered' if value in panel_ids else
                                              ('shared context' if value=='*' else 'incidental; excluded'))
    merged.to_csv(REPORT/'source-inventory.csv',index=False)
    base=RT/'five-minute-14/dataset'
    def overlap(name,q,paths,quality):
        result=con.execute(q,[str(p) for p in paths]).df()
        result.insert(0,'comparison',name);result['comparison_rule']=quality
        return result

    stages=[]
    def compare_bar(name, left, right, left_sql='SELECT * FROM read_parquet(?)',right_sql='SELECT * FROM read_parquet(?)'):
        q=f"""WITH a AS ({left_sql}),b AS ({right_sql}),j AS (
           SELECT coalesce(a.instrument_id,b.instrument_id) instrument_id,
            a.timestamp IS NOT NULL AND b.timestamp IS NOT NULL AS present_both,
            b.timestamp IS NULL AS left_only,a.timestamp IS NULL AS right_only,
            a.open!=b.open OR a.high!=b.high OR a.low!=b.low OR a.close!=b.close AS price_diff,
            abs(a.volume-b.volume)>1e-8+1e-6*greatest(a.volume,b.volume) AS volume_diff,
            (a.available_at IS DISTINCT FROM b.available_at) AS clock_diff FROM a FULL JOIN b USING(instrument_id,timestamp))
            SELECT instrument_id,count(*) FILTER(WHERE present_both) AS common,
            count(*) FILTER(WHERE left_only) AS only_left,count(*) FILTER(WHERE right_only) AS only_right,
            count(*) FILTER(WHERE present_both AND price_diff) AS different_ohlc,
            count(*) FILTER(WHERE present_both AND volume_diff) AS different_volume,
            count(*) FILTER(WHERE present_both AND clock_diff) AS different_availability FROM j GROUP BY 1 ORDER BY 1"""
        stages.append(overlap(name,q,[left,right],'OHLC exact; volume abs tol 1e-8 + 1e-6*max(volumes); timing independently compared including one-sided missing receipts'))
    compare_bar('original vs corrected native five-minute inputs',base/'bars.parquet',CORE/'bars.parquet')
    compare_bar('retained first-vintage vs official API minute',stage/'recent-observed.parquet',stage/'public-candles.parquet')
    compare_bar('local canonical vs local first-vintage recent overlap',stage/'recent-canonical.parquet',stage/'recent-observed.parquet')
    extract="""SELECT 'hyperliquid:mainnet:perp:'||symbol instrument_id,t timestamp,receipt available_at,
        o AS open,h AS high,l AS low,c AS close,v AS volume FROM read_parquet(?) {filt}
        QUALIFY row_number() OVER(PARTITION BY symbol,t ORDER BY receipt DESC NULLS LAST)=1"""
    compare_bar('November VPS vs eligible local native recorder extracts: last retained receipt',RT/'november-gap/raw/vps-minutes.parquet',
                RT/'november-gap/raw/recorder-minutes.parquet',extract.format(filt=''),
                extract.format(filt="WHERE source IN ('hyperliquid_websocket','hyperliquid_candleSnapshot')"))
    pd.concat(stages,ignore_index=True).to_csv(REPORT/'source-disagreements.csv',index=False)
    # Detect changed payloads across differing observation receipts, as distinct from repeated timestamps.
    revisions=con.execute("""WITH g AS (SELECT instrument_id,feature,event_at,count(*) n,
         count(DISTINCT value) vals,count(DISTINCT available_at) vintages FROM read_parquet(?) GROUP BY ALL)
         SELECT instrument_id,feature,sum(n) AS source_rows,count(*) event_keys,count(*) FILTER(WHERE n>1) repeated_event_keys,
         count(*) FILTER(WHERE vintages>1) multi_receipt_events,count(*) FILTER(WHERE vals>1) changed_value_events
         FROM g GROUP BY 1,2 ORDER BY 1,2""",[str(CORE/'observations.parquet')]).df()
    revisions.to_csv(REPORT/'context-revisions.csv',index=False)
    con.close()


if __name__=='__main__':
    main()
