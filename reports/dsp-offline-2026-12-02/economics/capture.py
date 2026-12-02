"""Capture only the eight historical contract windows. Every file records a retrieval clock."""
import concurrent.futures
import hashlib
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit, unquote
from urllib.request import urlopen

import duckdb
import pandas as pd
import psycopg

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
R=ROOT/".runtime/dsp-v3"
REPORT=ROOT/"reports/dsp-measurement-2026-12-02/economics"
OUT=R/"offline-20261202/economics"
RAW=OUT/"raw"
MIN=60000
CASES=pd.read_csv(REPORT/"unresolved.csv").drop_duplicates(["origin","coin"])[["origin","coin"]].copy()
CASES["sym"]=CASES.coin.str.split(":").str[-1]
assert len(CASES)==8


def save(path,data):
    path.write_text(json.dumps(data,indent=2,default=str)+"\n")


def now():
    return time.time_ns()//1_000_000


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def postgres(recorder):
    if recorder:
        conn=dict(service="centrypto-dsp-history")
    else:
        env=dict(s.split("=",1) for s in (ROOT/".env.local").read_text().splitlines() if "=" in s)
        uri=urlsplit(env["MARKET_DATABASE_URL"].strip(chr(34)+chr(39)))
        conn=dict(host=uri.hostname,port=uri.port,user=unquote(uri.username),password=unquote(uri.password),dbname=uri.path[1:])
    dest=RAW/("recorder-db.json" if recorder else "vps-db.json")
    if dest.exists():
        return
    with psycopg.connect(**conn,connect_timeout=12,options="-c default_transaction_read_only=on -c statement_timeout=60000") as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        query_clock=now()
        catalog=db.execute("select table_schema,table_name from information_schema.tables where table_schema in ('mainnet','public') order by 1,2").fetchall()
        statements = {
            "candle":"""SELECT open_at t, 60000 period,o,h,l,c,v,received_at receipt,archived_at,source,origin lineage FROM public.candle WHERE symbol=%s AND open_at>=%s AND open_at<%s""",
            "candle_observation":"""SELECT open_at t,60000 period,o,h,l,c,v,received_at receipt,recorded_at,archived_at,source FROM public.candle_observation WHERE symbol=%s AND open_at>=%s AND open_at<%s"""
        } if recorder else {
            name:f"""SELECT (extract(epoch from "openTime")*1000)::bigint t,case when timeframe='5m' then 300000 else 60000 end period,open o,high h,low l,close c,volume v,
                 (extract(epoch from "receivedAt")*1000)::bigint receipt,source {', (extract(epoch from "recordedAt")*1000)::bigint recorded_at' if name.endswith('Observation') else ''}
                 FROM mainnet."{name}" WHERE symbol=%s AND timeframe IN ('1m','5m') AND "openTime">=to_timestamp(%s/1000.0) AND "openTime"<to_timestamp(%s/1000.0)""" for name in ("MarketCandle","MarketCandleObservation")
        }
        cases={}
        for row in CASES.itertuples():
            groups={}
            for name,query in statements.items():
                cur=db.execute(query,(row.sym,row.origin,row.origin+5*MIN))
                groups[name]=[dict(zip([c.name for c in cur.description],line)) for line in cur.fetchall()]
            cases[f"{row.sym}-{row.origin}"]=groups
        save(dest,dict(start_ms=query_clock,end_ms=now(),catalog=catalog,sql=statements,cases=cases))


def venue():
    sys.path.insert(0,str(ROOT/"research/dsp/examples"))
    from download_crypto_roster import PublicInfo
    client=PublicInfo()
    for row in CASES.itertuples():
        for interval in ("1m","5m"):
            path=RAW/f"native-{row.sym}-{row.origin}-{interval}.json"
            if path.exists():
                continue
            query=dict(type="candleSnapshot",req=dict(coin=row.sym,interval=interval,startTime=row.origin,endTime=row.origin+5*MIN-1))
            start=now()
            rows=client.call(query,25)
            save(path,dict(query=query,request_ms=start,received_ms=now(),rows=rows))


def archive():
    links={
      "reservoir":("Hydromancer/hyperliquid-reservoir","6b40203b4363771c26d4b1ecfda7dca92263e3d4","fills_perp/hyperliquid/fills_perp_hyperliquid_2026-08-23.parquet"),
      "ironflow":("ironflow/hyperliquid-trades","87c35d7c9794e8aa127e3fbc7def1eff5e0b80dd","data/2026-08-23.parquet")}
    for name,(repo,revision,rel) in links.items():
        path=RAW/f"{name}-ticks.parquet"
        receipt=path.with_suffix(".json")
        if receipt.exists():
            assert digest(path)==json.loads(receipt.read_text())["sha256"]
            continue
        link=f"https://huggingface.co/datasets/{repo}/resolve/{revision}/{rel}"
        start=now()
        with urlopen(f"https://huggingface.co/api/datasets/{repo}/revision/{revision}",timeout=30) as reply:
            catalog=json.load(reply)
        dates=[str(x) for x in sorted(CASES.origin.map(lambda x:pd.Timestamp(x,unit="ms",tz="UTC").date()).unique())]
        available={day:any(day+".parquet" in x["rfilename"] and (name=="ironflow" or "fills_perp/hyperliquid/" in x["rfilename"]) for x in catalog["siblings"]) for day in dates}
        assert available=={day:day=="2026-08-23" for day in dates} and catalog["sha"]==revision
        fields="coin,dex,asset_class,quote_symbol,price,size,side,crossed,trade_id,direction" if name=="reservoir" else "coin,dex,market,market_class,price,size,taker_side,block,tid"
        # Also capture two minutes on each side so sample cutoffs are observable.
        with duckdb.connect(config={"threads":2}) as db:
            db.execute("load httpfs")
            sql=f"""SELECT {fields},epoch_ms(timestamp) t,file_row_number seq FROM read_parquet(?,file_row_number=true)
                    WHERE coin='TRUMP' AND timestamp>=to_timestamp(1787472780) AND timestamp<to_timestamp(1787473320)
                    ORDER BY file_row_number"""
            db.execute("COPY ("+sql+") TO ? (FORMAT PARQUET)",[link,str(path)])
        save(receipt,dict(source_url=link,revision=revision,catalog_date_present=available,sql=sql,request_ms=start,received_ms=now(),sha256=digest(path)))
    market=RAW/"ironflow-market-clock.csv"
    if not market.exists():
        with duckdb.connect(config={"threads":2}) as db:
            db.execute("load httpfs")
            source=json.loads((RAW/"ironflow-ticks.json").read_text())["source_url"]
            query="""select epoch_ms(time_bucket(interval '1 minute',timestamp)) t,count(*) fills,
                     min(block) first_block,max(block) last_block,min(epoch_ms(timestamp)) first_ms,
                     max(epoch_ms(timestamp)) last_ms from read_parquet(?) where timestamp>=to_timestamp(1787472780)
                     and timestamp<to_timestamp(1787473320) group by 1 order by 1"""
            db.execute(query,[source]).df().to_csv(market,index=False)


if __name__=="__main__":
    RAW.mkdir(exist_ok=True,parents=True)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs=[pool.submit(postgres,r) for r in (False,True)]+[pool.submit(f) for f in (venue,archive)]
        for job in jobs:
            job.result()
