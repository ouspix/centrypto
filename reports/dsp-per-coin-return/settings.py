from pathlib import Path
import hashlib
import json
import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
RT=ROOT/".runtime/dsp-v3"
OUT=RT/"per-coin-return"
EVID=HERE/"evidence"
MIN=60000
HOUR=60*MIN
H=30
MAY,DEV,JUNE,END=[pd.Timestamp(d,tz="UTC").value//1000000 for d in ("2026-05-01","2026-05-21","2026-06-01","2026-12-01 07:40")]
N=(END-MAY)//MIN
COINS=pd.read_csv(HERE.parent/"dsp-movement-joint/evidence/roster.csv").permanent_id.str.rsplit(":",n=1).str[-1].tolist()
def digest(path):
    with path.open("rb") as stream: return hashlib.file_digest(stream,"sha256").hexdigest()
def savej(path,value): path.write_text(json.dumps(value,indent=2,allow_nan=False)+"\n")
def alloc(name,shape,dtype):
    return np.lib.format.open_memmap(OUT/(name+".npy"),mode="w+",dtype=dtype,shape=shape)
def arr(name): return np.load(OUT/(name+".npy"),mmap_mode="r")
