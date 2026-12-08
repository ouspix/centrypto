"""Retrieve only historical endpoint windows requested by the frozen signals."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import zlib
import pandas as pd
from inputs import RT, OUT, FIVE, sha
import trade_input
import portal
import tardis_sample

DEST=OUT/"raw"


def recorder(w):
    import psycopg
    folder=DEST/"recorder"
    folder.mkdir(exist_ok=True)
    file=folder/"receipts.json"
    if file.exists():
        return
    passfile=RT/"db/pgpass"
    host,port,db,user,_=next(line.split(":",4) for line in passfile.read_text().splitlines()
                             if line.split(":",4)[2]=="ordered_shadow")
    query="""select event_ms,received_ms,payload from public_market.observation
             where source='hl_trade' and symbol=%s and event_ms >= %s and event_ms < %s
             order by event_ms,received_ms,fingerprint"""
    receipts=[]
    with psycopg.connect(host=host,port=port,dbname=db,user=user,passfile=str(passfile),connect_timeout=8,
            options="-c default_transaction_read_only=on -c statement_timeout=25000") as conn:
        with conn.cursor() as cur:
            cur.execute("set transaction isolation level repeatable read read only")
            for day,g in w[w.date.ge("2026-11-22")].groupby("date"):
                path=folder/f"{day}.parquet"
                rows=[]
                for r in g.itertuples():
                    cur.execute(query,(r.symbol,r.origin,r.origin+FIVE))
                    for seq,(tm,received,payload) in enumerate(cur.fetchall()):
                        p=json.loads(zlib.decompress(payload))
                        assert p["coin"]==r.symbol and int(p["time"])==tm
                        rows.append((r.origin,r.symbol,tm,received,float(p["px"]),float(p["sz"]),int(p["tid"]),seq))
                df=pd.DataFrame(rows,columns=["origin","coin","event_ms","received_ms","price","size","trade_id","seq"])
                df.assign(dex="hyperliquid",asset_class="perp",quote_symbol="USDC").to_parquet(path,index=False)
                receipts.append(dict(date=day,requested=len(g),rows=len(df),source="ordered_shadow.public_market.observation/hl_trade",
                                     sha256=sha(path)))
                print(day,len(df),flush=True)
    file.write_text(json.dumps(dict(days=receipts),indent=2)+"\n")


def tardis(job):
    symbol,keys=job
    market="KPEPE" if symbol=="kPEPE" else symbol
    r=tardis_sample.fetch((market,keys))
    if market!=symbol and r["status"]=="fetched":
        p=DEST/"tardis"/f"{symbol}.parquet"
        pd.read_parquet(DEST/"tardis"/f"{market}.parquet").assign(coin=symbol).to_parquet(p,index=False)
        r.update(symbol=symbol, source_symbol=market, selected_sha256=sha(p))
    return r


def run(kind):
    DEST.mkdir(exist_ok=True)
    w=pd.read_parquet(OUT/"endpoint-keys.parquet").drop_duplicates(["origin","symbol"])
    if kind=="reservoir":
        trade_input.CACHE=DEST/"trade-days"
        trade_input.CACHE.mkdir(exist_ok=True)
        catalog={r["path"][-18:-8]:r for r in json.loads((RT/"movement-trade-clock/source-catalog.json").read_text())}
        jobs=[(d,g,catalog[d]) for d,g in w.groupby("date") if d in catalog]
        fn=lambda job: trade_input.fetch_day(*job)
        workers=5
    elif kind=="sqd":
        portal.CACHE=DEST/"portal"
        portal.CACHE.mkdir(exist_ok=True)
        jobs=list(w[w.date.between("2026-11-18","2026-11-21")].groupby("origin"))
        fn,workers=portal.fetch,3
    elif kind=="recorder":
        recorder(w)
        return
    else:
        tardis_sample.DEST=DEST/"tardis"
        tardis_sample.DEST.mkdir(exist_ok=True)
        inherited=RT/"warning-issuance/transfer-source/tardis"
        for path in inherited.glob("*.csv.gz"):
            target=tardis_sample.DEST/path.name
            if not target.exists():
                target.hardlink_to(path)
        jobs=[(sym,set(g.origin)) for sym,g in w[w.date.eq("2026-12-01")].groupby("symbol")]
        fn,workers=tardis,3
    print(kind,len(jobs),"requests",flush=True)
    receipts=[]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i,r in enumerate(pool.map(fn,jobs),1):
            receipts.append(r)
            print(i,r.get("day",r.get("origin",r.get("symbol"))),r["status"],r.get("rows",0),flush=True)
    if kind=="tardis":
        (tardis_sample.DEST/"receipts.json").write_text(json.dumps(receipts,indent=2)+"\n")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("archive",choices=["reservoir","sqd","recorder","tardis"])
    run(p.parse_args().archive)
