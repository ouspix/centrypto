"""Use the verified daily Hyperliquid archive, with a dedicated cache for these alerts."""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
REPORTS = HERE.parents[2]
ROOT = REPORTS.parent
sys.path.insert(0,str(REPORTS/"dsp-warning-breakout"))
import print_extract
from print_extract import RT, MIN, CUTOFF, digest

RUN = RT/"three-percent-full-history/two-sided"
CACHE = RUN/"native-minutes"
EVID = HERE/"evidence"


def alert_list():
    ledger=RUN.parent/"alerts.parquet"
    expected=json.loads((HERE.parent/"evidence/results.json").read_text())["ledger"]
    assert digest(ledger)==expected
    data=pd.read_parquet(ledger,filters=[("task","=","open"),("arm","=","expanded"),("probability",">=",.5)])
    data=data[["origin","coin","period","probability"]].rename(columns={"coin":"symbol"}).sort_values(["origin","symbol"])
    assert not data.duplicated(["origin","symbol"]).any()
    assert data.groupby("period").size().to_dict()=={"early":367,"late":557}
    return data


def days_for(alerts):
    mins=pd.concat([alerts[["origin","symbol"]].assign(minute=alerts.origin+k*MIN) for k in range(63)])
    mins=mins[mins.minute<CUTOFF].copy()
    mins["bucket"]=mins.minute//(5*MIN)*(5*MIN)
    keys=mins[["bucket","symbol"]].drop_duplicates().sort_values(["bucket","symbol"])
    keys["date"]=pd.to_datetime(keys.bucket,unit="ms",utc=True).dt.strftime("%Y-%m-%d")
    return dict(tuple(keys.groupby("date",sort=True)))


def main():
    CACHE.mkdir(parents=True,exist_ok=True)
    EVID.mkdir(exist_ok=True)
    print_extract.CACHE=CACHE
    days=days_for(alert_list())
    catalog=print_extract.read_catalog()
    work=[(d,k,catalog.get(d)) for d,k in days.items()]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i,(date,status) in enumerate(pool.map(print_extract.extract_day,work),1):
            if i%10==0 or i==len(work):
                print(i,len(work),date,status,flush=True)


if __name__=="__main__":
    main()
