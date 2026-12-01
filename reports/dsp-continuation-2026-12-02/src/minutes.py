from shared import *
import duckdb,pandas as pd
def prepare():
    dest=W/'execution/minutes.parquet'
    if dest.exists():return dest
    con=duckdb.connect(config={'threads':3,'memory_limit':'3GB'})
    checks=pd.read_parquet(H/'november-gap/minute-checks.parquet').reset_index()
    con.execute("""CREATE TEMP TABLE m AS SELECT instrument_id,timestamp,open,high,low,close,volume,available_at,1 pri FROM read_parquet(?) WHERE timestamp NOT BETWEEN 1794960000000 AND 1795737599999 UNION ALL SELECT instrument_id,timestamp,open,high,low,close,volume,available_at,0 FROM read_csv_auto(?) WHERE timestamp>=1794700800000 AND timestamp<1794960000000""",[str(H/'crypto-roster-14/dataset/bars.parquet'),str(H/'full-history/full-dataset/bars.csv.gz')])
    for src in ('vps','recorder'):
        keep=checks.loc[checks[src+'_ohlcv']&(~checks.vps_ohlcv if src=='recorder' else True),['instrument_id','timestamp']]
        filt="WHERE source IN ('hyperliquid_websocket','hyperliquid_candleSnapshot')" if src=='recorder' else ''
        con.execute(f"""INSERT INTO m SELECT k.instrument_id,d.t,d.o,d.h,d.l,d.c,d.v,d.t+60000,0 FROM
        (SELECT * FROM read_parquet(?) {filt} QUALIFY row_number() OVER(PARTITION BY symbol,t ORDER BY receipt DESC NULLS LAST)=1) d
        JOIN keep k ON k.instrument_id='hyperliquid:mainnet:perp:'||d.symbol AND k.timestamp=d.t//300000*300000""",[str(H/'november-gap/raw'/f'{src}-minutes.parquet')])
    con.execute("COPY (SELECT * EXCLUDE(pri) FROM m QUALIFY row_number() OVER(PARTITION BY instrument_id,timestamp ORDER BY pri,available_at)=1 ORDER BY instrument_id,timestamp) TO ? (FORMAT PARQUET,COMPRESSION ZSTD)",[str(dest)+'.tmp'])
    Path(str(dest)+'.tmp').replace(dest);return dest
class MinuteTape:
    def __init__(self,p):
        d=pd.read_parquet(prepare());d=d[d.instrument_id.isin(p.asset_ids)];self.first=int(d.timestamp.min());self.assets=p.asset_ids
        assert self.first%MIN==0
        n=(int(d.timestamp.max())-self.first)//MIN+1
        i=((d.timestamp.values-self.first)//MIN).astype(int);a=d.instrument_id.map(dict(zip(p.asset_ids,range(len(p.asset_ids))))).to_numpy()
        for k in ('open','high','low','close','volume','available_at'):
            grid=np.full((n+1,len(p.asset_ids)),np.nan);grid[i,a]=d[k];setattr(self,k,grid)
    def ix(self,t):return np.where((t>=self.first)&(t<self.first+(len(self.open)-1)*MIN),(t-self.first)//MIN,len(self.open)-1).astype(int)
if __name__=='__main__':print(prepare())

