"""Extract timestamped native trades for complete hours from pinned daily archives."""
import json
from concurrent.futures import ThreadPoolExecutor
import duckdb
import pandas as pd

from target_windows import RT, PREVIOUS, ROOT, OUT, HOUR, dataset, missing, sha
from collect_native import FIELDS, write_tape


def extract(job):
    date,symbol,hours=job
    archived=RT/"joint-net-return/raw"/(date+".parquet")
    is_tardis=date=="2026-12-01"
    if is_tardis:
        archived=RT/"movement-trade-clock/tardis"/(symbol+".csv.gz")
    if not archived.is_file():return
    family="tardis" if is_tardis else "reservoir"
    paths=[OUT/f"{family}-{symbol}-{h}.parquet" for h in hours]
    if all(p.is_file() and p.with_suffix(".json").is_file() and
           sha(p)==json.loads(p.with_suffix(".json").read_text())["sha256"] for p in paths):return
    if is_tardis:
        meta=json.loads((archived.parent/"receipts.json").read_text())
        rec=next(r for r in meta if r["symbol"]==symbol)
        expected=rec["raw_sha256"]; url=rec["source"]
    else:
        rec=json.loads((RT/"joint-net-return/marks"/(date+".json")).read_text())
        assert rec["status"]=="verified"
        catalog=json.loads((RT/"movement-trade-clock/source-catalog.json").read_text())
        item=next(it for it in catalog if it["path"].endswith(date+".parquet"))
        expected=item["lfs"]["oid"]; assert rec["raw_sha256"]==expected
        url=rec["url"]
    assert sha(archived)==expected
    if is_tardis:
        data=pd.read_csv(archived)
        assert data.exchange.eq("hyperliquid").all() and data.symbol.eq(symbol).all()
        assert (data.timestamp%1000==0).all()
        data["event_ms"]=data.timestamp//1000
        data["seq"]=data.index
        data=data.rename(columns={"symbol":"coin","amount":"size","id":"trade_id"})
    with duckdb.connect(config={"threads":2,"TimeZone":"UTC"}) as db:
        for hour,path in zip(hours,paths):
            if is_tardis:
                frame=data[data.event_ms.between(hour,hour+HOUR-1)][FIELDS]
            else:
                frame=db.execute("""SELECT coin,epoch_ms(timestamp) event_ms,price::double price,
                                     size::double size,trade_id,file_row_number seq
                                     FROM read_parquet(?,file_row_number=true)
                                     WHERE crossed AND dex='hyperliquid' AND asset_class='perp' AND quote_symbol='USDC'
                                     AND coin=? AND timestamp>=? AND timestamp<?
                                     ORDER BY timestamp,file_row_number""",
                                     [str(archived),symbol,pd.Timestamp(hour,unit="ms",tz="UTC").to_pydatetime(),
                                     pd.Timestamp(hour+HOUR,unit="ms",tz="UTC").to_pydatetime()]).df()
            write_tape(path,frame,dict(source=url,raw_path=str(archived.relative_to(ROOT)),raw_sha256=expected,
                                       symbol=symbol,start=hour,end=hour+HOUR))
            print(family,symbol,hour,len(frame),flush=True)


if __name__=="__main__":
    by={}
    for symbol,minute in missing(dataset()):
        date=pd.Timestamp(minute,unit="ms",tz="UTC").strftime("%Y-%m-%d")
        by.setdefault((date,symbol),set()).add(minute//HOUR*HOUR)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(extract,[(d,s,sorted(h)) for (d,s),h in by.items()]))
