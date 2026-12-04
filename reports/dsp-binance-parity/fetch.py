"""Recover official candles for the remaining same-underlying contracts."""
import concurrent.futures
import json
from pathlib import Path
import sys
import pandas as pd
HERE=Path(__file__).resolve().parent
RT=HERE.parents[1]/".runtime/dsp-v3"
BASE=RT/"binance-parity"
sys.path.insert(0,str(HERE.parent/"dsp-program-closeout"))
import download

MAP={"BTC":"BTCUSDT","ETH":"ETHUSDT","HYPE":"HYPEUSDT","ZEC":"ZECUSDT","SOL":"SOLUSDT",
     "XMR":"XMRUSDT","NEAR":"NEARUSDT","LIT":"LITUSDT","XRP":"XRPUSDT","WLFI":"WLFIUSDT",
     "VVV":"VVVUSDT","TRUMP":"TRUMPUSDT","PUMP":"PUMPUSDT","kPEPE":"1000PEPEUSDT"}
ORIGINAL={"BTCUSDT","ETHUSDT","SOLUSDT","XRPUSDT"}

def recover():
    download.RAW=BASE/"raw"
    download.RAW.mkdir(parents=True,exist_ok=True)
    symbols=[s for s in MAP.values() if s not in ORIGINAL]
    month=pd.period_range("2026-04","2026-11",freq="M")
    todo=[(s,m) for s in symbols for m in month]
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        out=list(pool.map(lambda p:download.get(p[0],"monthly",p[1]),todo))
    (BASE/"extra-sources.json").write_text(json.dumps(out,indent=2)+"\n")
    print(pd.DataFrame(out).groupby(["symbol","status"]).size().to_string(),flush=True)
if __name__=="__main__":
    recover()
