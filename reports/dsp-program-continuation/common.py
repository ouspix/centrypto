"""Shared canonical paths, bounded experiment ledger and equal-day inference."""
import fcntl
import hashlib
import json
import resource
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RT = ROOT/".runtime/dsp-v3"
OUT = RT/"program-20261203"
OLD = HERE.parent/"dsp-offline-2026-12-02"
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0,str(OLD/"direction"))
from history import load_panel, features, MIN, DAY, CUTOFF, native_receipts, validate_minutes
from walk import months
BASE = RT/"offline-20261202"
HASH_REF = "182181c53e99b27bf0f6daa377fe8f553fce4027"
FROZEN_PRED = "308a2312e71b45d01574ecb7ffe9c0e1e515fed558f6449033f0fb719732af41"

def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def dump(p,value):
    p.write_text(json.dumps(value,indent=2,default=str)+"\n")

def ledger(id,state,**data):
    with (HERE/"experiments.jsonl").open("a") as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        f.write(json.dumps(dict(utc=pd.Timestamp.now(tz="UTC").isoformat(),experiment=id,state=state,**data),
                           default=str,separators=(",",":"))+"\n")

@contextmanager
def attempt(id,**detail):
    ledger(id,"started",**detail)
    cpu = time.process_time()
    start = time.monotonic()
    try:
        yield
    except BaseException as e:
        ledger(id,"failed",seconds=round(time.monotonic()-start,3),reason=repr(e),**detail)
        raise
    else:
        ledger(id,"completed",seconds=round(time.monotonic()-start,3),cpu_seconds=round(time.process_time()-cpu,3),
               peak_process_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,**detail)

def pq(frame,path):
    tmp=path.with_suffix(".partial")
    frame.to_parquet(tmp,index=False,compression="zstd")
    tmp.replace(path)

def equal_day(o,v):
    return pd.Series(v).groupby(o//DAY).mean()

def blocks(daily):
    daily=np.asarray(daily,float)
    if not len(daily) or np.isfinite(daily).sum()<2:
        return []
    rng=np.random.default_rng(20261203)
    result=[]
    for size in (3,7,14):
        begin=rng.integers(len(daily),size=(1999,(len(daily)+size-1)//size))
        ix=((begin[:,:,None]+np.arange(size))%len(daily)).reshape(1999,-1)[:,:len(daily)]
        values=daily[ix]
        denom=np.isfinite(values).sum(axis=1)
        draws=np.nansum(values,axis=1)[denom>0]/denom[denom>0]
        lo,hi=np.quantile(draws,[.025,.975])
        se=draws.std(ddof=1)
        result.append(dict(block=size,low=lo,high=hi,bootstrap_se=se,mde80_proxy=2.4865*se,finite_draws=len(draws)))
    return result

def checked_patch():
    p=BASE/"economics/minute-corrections.parquet"
    expected=(OLD/"direction/accepted-minutes.sha256").read_text().split()[0]
    if sha(p)!=expected:
        raise ValueError("unapproved historical patch")
    return p

def panel():
    p=load_panel()
    p["signed"],p["vol"],p["direction_reason"]=features(p)
    return p

def verify_direction():
    for line in (OLD/"direction/seal.sha256").read_text().splitlines():
        expected,name=line.split()
        if sha(ROOT/name)!=expected:
            raise ValueError(f"changed frozen input: {name}")
    tape=BASE/"direction/predictions.parquet"
    if sha(tape)!=FROZEN_PRED:
        raise ValueError("changed frozen predictions")
    fit=pd.read_csv(BASE/"direction/folds.csv")
    for row in fit.itertuples():
        if sha(BASE/f"direction/fit-{row.fold}.joblib")!=row.model_sha256:
            raise ValueError(f"changed fold: {row.fold}")
    return tape

def stage_mask(origin,end,ready,start,cut):
    return (origin>=start)&(origin<cut)&(end<cut)&(ready>0)&(ready<cut)
