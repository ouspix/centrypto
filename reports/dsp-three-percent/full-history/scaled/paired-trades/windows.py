"""Verify the frozen warning ledger and extract the native windows needed for exits."""
import json
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

STUDY = Path(__file__).resolve().parent
sys.path.insert(0,str(STUDY.parent))
from scaled_data import ar, WORK

sys.path.insert(0,str(STUDY.parents[1]/"two-sided"))
import extract_windows as original
import print_extract

RUN = WORK/"paired-trades"
CACHE = RUN/"native-minutes"
EVID = STUDY/"evidence"


def warnings():
    ledger = WORK/"alerts.parquet"
    width_path = WORK/"width.npy"
    sealed = STUDY.parent/"evidence"
    assert ar.digest(ledger) == json.loads((sealed/"results.json").read_text())["ledger"]
    assert ar.digest(width_path) == json.loads((sealed/"sources.json").read_text())["derived"]["width"]
    df = pd.read_parquet(ledger,filters=[("arm","=","network"),("horizon","=",5)],
                         columns=["origin","coin","period","probability","width_pct"])
    df = df[df.probability.astype(float)>=.2].rename(columns={"coin":"symbol"}).sort_values(["origin","symbol"]).copy()
    assert not df.duplicated(["origin","symbol"]).any()
    w = np.load(width_path,mmap_mode="r")[(df.origin.to_numpy()-ar.START)//ar.MIN,
                 pd.Categorical(df.symbol,categories=ar.COINS).codes,0].astype(float)
    np.testing.assert_allclose(df.width_pct,w*100,rtol=1e-6)
    df["sigma"] = w/5
    assert (df.sigma>0).all() and np.isfinite(df.sigma).all()
    assert df.groupby("period").size().tolist()==[490,1551]
    assert df[df.probability.astype(float)>=.3].groupby("period").size().tolist()==[14,77]
    return df


def days_for(df):
    base = df[["origin","symbol"]]
    # Latest entry < origin+1m; timeout at entry+5m, then +2s latency and up to 60s for fill.
    minutes = pd.concat([base.assign(minute=base.origin+k*ar.MIN) for k in range(8)])
    minutes = minutes[minutes.minute<ar.END].copy()
    minutes["bucket"] = minutes.minute//300000*300000
    keys = minutes[["bucket","symbol"]].drop_duplicates().sort_values(["bucket","symbol"])
    keys["date"] = pd.to_datetime(keys.bucket,unit="ms",utc=True).dt.strftime("%Y-%m-%d")
    return dict(tuple(keys.groupby("date",sort=True)))


def extract():
    CACHE.mkdir(parents=True,exist_ok=True)
    EVID.mkdir(exist_ok=True)
    print_extract.CACHE = CACHE
    days = days_for(warnings())
    catalog = print_extract.read_catalog()
    jobs = [(d,k,catalog.get(d)) for d,k in days.items()]
    records = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for date,status in pool.map(print_extract.extract_day,jobs):
            records.append(dict(date=date,raw_available=status!="no_reservoir",five_minute_coin_buckets=len(days[date])))
            if len(records)%25==0: print("Archive days",len(records),"/",len(jobs),flush=True)
    pd.DataFrame(records).to_csv(EVID/"archive-days.csv",index=False)
    print("Archive verified through",records[-1]["date"],flush=True)


if __name__=="__main__":
    extract()
