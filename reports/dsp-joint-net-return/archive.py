"""Recover pinned free native fills and retain per-minute endpoint and OHLCV evidence."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import argparse, hashlib, json, subprocess, time
import duckdb
import pandas as pd

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
RT=ROOT/'.runtime/dsp-v3'
OUT=RT/'joint-net-return'
REV='6b40203b4363771c26d4b1ecfda7dca92263e3d4'
CAT=RT/'movement-trade-clock/source-catalog.json'
COINS=pd.read_csv(HERE.parent/'dsp-movement-joint/evidence/roster.csv').permanent_id.str.rsplit(':',n=1).str[-1].tolist()
def digest(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def get(item):
    date=item['path'][-18:-8]
    path=OUT/'raw'/f'{date}.parquet'
    dest=OUT/'marks'/f'{date}.parquet'
    receipt=dest.with_suffix('.json')
    try:
        if receipt.exists():
            rec=json.loads(receipt.read_text())
            if rec['status']=='verified' and digest(dest)==rec['marks_sha256']: return date,'cached'
        url='https://huggingface.co/datasets/Hydromancer/hyperliquid-reservoir/resolve/'+REV+'/'+item['path']
        sha=item['lfs']['oid']
        if not path.exists():
            tmp=path.with_suffix('.download')
            subprocess.run(['curl','-fsSL','--retry','2','--max-time','360','-o',str(tmp),url+'?download=true'],check=True)
            if tmp.stat().st_size!=item['size'] or digest(tmp)!=sha: raise ValueError(f'archive length/hash mismatch ({tmp.stat().st_size} bytes)')
            tmp.replace(path)
        else: assert digest(path)==sha
        with duckdb.connect(config={'threads':2,'memory_limit':'1GB','TimeZone':'UTC'}) as db:
            cols=db.execute('describe select * from read_parquet(?)',[str(path)]).df().column_name.tolist()
            assert {'crossed','price','size','timestamp','coin','trade_id','dex','quote_symbol','asset_class'}<=set(cols)
            data=db.execute("""
             WITH t AS (SELECT coin,epoch_ms(timestamp) t,price::double p,size::double q,trade_id id,file_row_number seq
                 FROM read_parquet(?,file_row_number=true) WHERE crossed AND dex='hyperliquid' AND asset_class='perp' AND quote_symbol='USDC' AND coin IN (SELECT unnest(?))),
             m AS (SELECT *,t//60000*60000 AS bar_ms FROM t)
             SELECT coin, bar_ms,first(p ORDER BY t,seq) o,max(p) h,min(p) l,last(p ORDER BY t,seq) c,sum(q) v,
                 count(*) n,count(distinct id) ids,count(*) filter(where p<=0 or q<=0 or not isfinite(p) or not isfinite(q)) invalid,
                 first(id ORDER BY t,seq) id0,min(t) t0,
                 first(p ORDER BY t,seq) filter(where t>=bar_ms+2000) p2,min(t) filter(where t>=bar_ms+2000) t2,
                 first(id ORDER BY t,seq) filter(where t>=bar_ms+2000) id2,
                 first(p ORDER BY t,seq) filter(where t>=bar_ms+10000) p10,min(t) filter(where t>=bar_ms+10000) t10,
                 min(p) filter(where t>=bar_ms+2000) low2,max(p) filter(where t>=bar_ms+2000) high2
             FROM m GROUP BY coin,bar_ms ORDER BY bar_ms,coin""",[str(path),COINS]).df().rename(columns={"bar_ms":"minute"})
        tmp=dest.with_suffix('.tmp')
        data.to_parquet(tmp,index=False,compression='zstd');tmp.replace(dest)
        receipt.write_text(json.dumps(dict(date=date,status='verified',url=url,revision=REV,raw_sha256=sha,bytes=item['size'],marks_sha256=digest(dest),rows=len(data),retrieved_utc=pd.Timestamp.now(tz='UTC').isoformat()),indent=2))
        return date,'verified'
    except Exception as exc:
        receipt.write_text(json.dumps(dict(date=date,status='unavailable',error=str(exc),revision=REV,source=item['path']),indent=2))
        return date,str(exc)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('start');p.add_argument('end');p.add_argument('--workers',type=int,default=3);a=p.parse_args()
    items=[x for x in json.loads(CAT.read_text()) if a.start<=x['path'][-18:-8]<=a.end]
    for folder in ('raw','marks'): (OUT/folder).mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        for record in pool.map(get,items): print(*record,flush=True)
