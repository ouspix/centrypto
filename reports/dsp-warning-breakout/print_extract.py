"""Prepare immutable native trade windows for the predeclared watch clocks."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest, sha256
from pathlib import Path
import json
import duckdb
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RT = ROOT / ".runtime/dsp-v3"
ARCH = RT / "joint-net-return"
OUT = RT / "warning-breakout"
CACHE = OUT / "daily-prints"
MIN = 60000
DAY = 86400000
CUTOFF = int(pd.Timestamp("2026-12-01 07:40Z").timestamp()*1000)

def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()

def requested_days(watch):
    base = watch[["origin","symbol"]].drop_duplicates()
    minute = pd.concat([base.assign(minute=base.origin+i*MIN) for i in range(38)],ignore_index=True)
    minute = minute[minute.minute<CUTOFF].copy()
    minute["bucket"] = minute.minute//(5*MIN)*(5*MIN)
    keys = minute[["bucket","symbol"]].drop_duplicates().sort_values(["bucket","symbol"])
    keys["date"] = pd.to_datetime(keys.bucket,unit="ms",utc=True).dt.strftime("%Y-%m-%d")
    return dict(tuple(keys.groupby("date",sort=True)))

def read_catalog():
    return {i["path"][-18:-8]:i for i in json.loads((RT/"movement-trade-clock/source-catalog.json").read_text())}

def extract_day(item):
    date, keys, catalog = item
    out = CACHE / (date+".parquet")
    receipt = CACHE / (date+".json")
    raw = ARCH / "raw" / (date+".parquet")
    if not raw.is_file():
        return date,"no_reservoir"
    source_receipt = ARCH / "marks" / (date+".json")
    rec = json.loads(source_receipt.read_text())
    assert rec["status"]=="verified" and raw.stat().st_size==rec["bytes"]==catalog["size"]
    expected = catalog["lfs"]["oid"]
    assert rec["raw_sha256"]==expected
    key_digest = sha256(keys[["bucket","symbol"]].to_csv(index=False).encode()).hexdigest()
    if receipt.exists():
        saved=json.loads(receipt.read_text())
        if saved["keys_sha256"]==key_digest and saved["raw_sha256"]==expected and out.is_file() and digest(out)==saved["cache_sha256"]:
            return date,"verified_cache"
    assert digest(raw)==expected,raw
    query = """
    COPY (
      WITH t AS (
        SELECT coin, epoch_ms(timestamp) t, price::DOUBLE p, trade_id id, file_row_number seq
        FROM read_parquet(?,file_row_number=true)
        WHERE crossed AND dex='hyperliquid' AND asset_class='perp' AND quote_symbol='USDC'
      ), keep AS (
        SELECT t.* FROM t JOIN keys k ON k.symbol=t.coin AND k.bucket=t.t//300000*300000
      )
      SELECT coin AS symbol,t//60000*60000 AS minute,
             list(t ORDER BY t,seq) AS t,list(p ORDER BY t,seq) AS p,list(id ORDER BY t,seq) AS ids
      FROM keep GROUP BY coin,minute ORDER BY minute,coin
    ) TO ? (FORMAT PARQUET,COMPRESSION ZSTD)
    """
    temp=out.with_suffix(".tmp")
    with duckdb.connect(config={"threads":2,"memory_limit":"1GB","TimeZone":"UTC"}) as db:
        db.register("keys",keys[["bucket","symbol"]])
        db.execute(query,[str(raw),str(temp)])
    temp.replace(out)
    metadata=dict(date=date,raw_path=str(raw.relative_to(ROOT)),raw_sha256=expected,
                  marks_sha256=rec["marks_sha256"],input_receipt_sha256=digest(source_receipt),
                  keys_sha256=key_digest,cache_sha256=digest(out))
    temp=receipt.with_suffix(".tmp");temp.write_text(json.dumps(metadata,indent=2));temp.replace(receipt)
    return date,"verified_raw"

def extract(watch):
    CACHE.mkdir(parents=True,exist_ok=True)
    days=requested_days(watch)
    cat=read_catalog()
    with ThreadPoolExecutor(max_workers=4) as worker:
        for i,(date,state) in enumerate(worker.map(extract_day,((d,k,cat.get(d)) for d,k in days.items()))):
            if i%10==0 or i==len(days)-1:
                print(i+1,len(days),date,state,flush=True)
    return days

if __name__=="__main__":
    extract(pd.read_parquet(OUT/"watches.parquet"))
