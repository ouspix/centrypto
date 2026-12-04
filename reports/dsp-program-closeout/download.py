"""Download frozen Binance native-minute archives and validate exchange checksums."""
import hashlib
from pathlib import Path
import urllib.request
import urllib.error
import concurrent.futures
import json
import pandas as pd

HERE=Path(__file__).resolve().parent
BASE=HERE.parents[1]/".runtime/dsp-v3/program-closeout"
RAW=BASE/"binance"
SYMBOLS=("BTCUSDT","ETHUSDT","SOLUSDT","XRPUSDT")
MONTHS=pd.period_range("2025-11","2026-11",freq="M")
URL="https://data.binance.vision/data/futures/um"
RAW.mkdir(parents=True,exist_ok=True)

def get(symbol,kind,date):
    name=f"{symbol}-1m-{date}.zip"
    uri=f"{URL}/{kind}/klines/{symbol}/1m/{name}"
    out=RAW/name
    def retrieve(url):
        with urllib.request.urlopen(url,timeout=18) as reply:
            return reply.read()
    for attempt in range(3):
        try:
            checksum=Path(str(out)+".CHECKSUM")
            payload=checksum.read_bytes() if checksum.exists() else retrieve(uri+".CHECKSUM")
            expected=payload.split()[0].decode()
            data=out.read_bytes() if out.exists() else retrieve(uri)
            actual=hashlib.sha256(data).hexdigest()
            if actual!=expected:
                raise ValueError(f"{name} checksum mismatch")
            if not out.exists():out.write_bytes(data)
            if not checksum.exists():checksum.write_bytes(payload)
            return dict(symbol=symbol,archive=kind,period=str(date),source=uri,status="verified",sha256=actual,bytes=len(data))
        except urllib.error.HTTPError as e:
            if e.code in (403,404):
                return dict(symbol=symbol,archive=kind,period=str(date),source=uri,status=f"HTTP {e.code}")
            error=str(e)
        except (OSError,ValueError) as e:
            error=str(e)
    return dict(symbol=symbol,archive=kind,period=str(date),source=uri,status=error)

def main():
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        rows=list(pool.map(lambda row:get(row[0],"monthly",row[1]),[(s,m) for s in SYMBOLS for m in MONTHS]))
        missing=[(r["symbol"],d.strftime("%Y-%m-%d")) for r in rows if r["status"]!="verified"
                 for d in pd.date_range(pd.Period(r["period"]).start_time,pd.Period(r["period"]).end_time,freq="D")]
        rows.extend(pool.map(lambda row:get(row[0],"daily",row[1]),missing))
    (BASE/"sources.json").write_text(json.dumps(rows,indent=2)+"\n")
    print(pd.DataFrame(rows).groupby(["archive","status"]).size().to_string())
if __name__=="__main__":
    main()
