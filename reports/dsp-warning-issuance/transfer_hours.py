"""Use independent native hourly checksums on transfer windows missing minute corroboration."""
import argparse
import numpy as np
import pandas as pd

from inputs import KEY, OUT
from transfer import SOURCE
import hours
import supplement
import adjudicate as validation
from exact_replay import native_values, official_values

DEST = SOURCE/"hours"


def request_hours():
    records = pd.read_parquet(OUT/"transfer-recovery-early.parquet")
    need = records[~records.accepted & records.method.eq("insufficient_native_completeness")].copy()
    need["hour"] = need.origin//hours.HOUR*hours.HOUR
    return need[["hour","symbol","date"]].drop_duplicates().sort_values(["date","hour","symbol"])


def apply():
    approved = pd.read_parquet(DEST/"validated.parquet")
    a = pd.read_parquet(OUT/"transfer-recovery-early.parquet")
    windows = pd.read_parquet(SOURCE/"plan.parquet")
    failed = a[~a.accepted&a.method.eq("insufficient_native_completeness")]
    subset = windows.merge(failed[KEY],on=KEY,validate="one_to_one")
    if subset.empty:
        pd.DataFrame().to_parquet(OUT/"transfer-recovery-hourly.parquet",index=False)
        return
    native = native_values(subset)
    official = official_values()
    validation.OUT = SOURCE
    supplement.DEST = DEST
    rows = []
    for day, part in subset.groupby("date"):
        tape,verified=supplement.hour_slices(day,approved)
        if not verified:
            continue
        source=validation.load_day(day,part)
        for r in part.itertuples():
            key=(r.origin,r.symbol)
            if key not in tape:
                continue
            t=tape[key]
            candidates=source.get(key,[])
            matching=[src for src in candidates if src[0]=="reservoir" and len(src[2])==len(t)]
            if not matching:
                continue
            a,b=validation.signature(matching[0][2]),validation.signature(t)
            if not all(np.array_equal(x,y) for x,y in zip(a,b)):
                continue
            s,d,_,_,_=matching[0]
            row=validation.adjudicate(r,[(s,d,t,True,None),*candidates],
                        native[r.origin,r.asset],official.get(key),None)
            if row["accepted"]:
                row["method"]="official_hour_count_ohlcv_verified"
                rows.append(row)
    pd.DataFrame(rows).to_parquet(OUT/"transfer-recovery-hourly.parquet",index=False)
    print(f"{len(rows)} extra transfer windows checked by full native hour.",flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("step",choices=["fetch","validate"])
    hours.DEST=DEST
    hours.plan_hours=request_hours
    if p.parse_args().step=="fetch":
        if len(request_hours()):
            hours.fetch()
        else:
            DEST.mkdir(exist_ok=True)
    else:
        if len(request_hours()):
            hours.validate_hours()
        apply()
