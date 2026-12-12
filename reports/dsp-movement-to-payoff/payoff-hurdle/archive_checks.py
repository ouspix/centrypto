"""Verify the frozen underlying daily archives before extracting any requested endpoints."""
import argparse
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from experiment import ar,RUN,FOLDS
from target_tools import digest,write_json
import strict_dense as st

RAW=ar.RT/"joint-net-return/raw"
SEALS=RUN/"raw-hashes"

def identity(file):
    s=file.stat()
    return dict(inode=s.st_ino,bytes=s.st_size,modified=s.st_mtime_ns)

def verified_raw(day,expected):
    p=RAW/f"{day}.parquet"
    proof=SEALS/f"{day}.json"
    import json
    stat=identity(p)
    if proof.exists() and json.loads(proof.read_bytes())==dict(sha256=expected,stat=stat):
        return "cached"
    assert digest(p)==expected and identity(p)==stat,p
    write_json(proof,dict(sha256=expected,stat=stat))
    return "verified"

def main():
    SEALS.mkdir(exist_ok=True)
    lo=min(x[0] for x in FOLDS.values())
    hi=max(b for _,g in FOLDS.values() for _,b in g)
    dates=pd.date_range(pd.Timestamp(lo,unit="ms"),pd.Timestamp(hi,unit="ms").normalize())
    cat=st.print_extract.read_catalog()
    tasks=[(str(d.date()),cat[str(d.date())]["lfs"]["oid"]) for d in dates if
           (RAW/f"{d.date()}.parquet").exists()]
    with ThreadPoolExecutor(max_workers=2) as pool:
        for i,r in enumerate(pool.map(lambda x:verified_raw(*x),tasks),1):
            if i%20==0 or i==len(tasks):
                print("Verified raw days",i,"of",len(tasks),r,flush=True)
if __name__=="__main__":main()
