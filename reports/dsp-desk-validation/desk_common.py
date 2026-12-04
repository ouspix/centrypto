from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"dsp-native-audit"))
from audit_common import (OUT as AUDIT,RT,ZIP,PREV,PARITY,DAY,MIN,Q,TABLE,CUT,ladder,pq,sha,
                          avg_loss,quantiles,score_dates,replay)
ROOT=HERE.parents[1]
OUT=RT/"dsp-desk-validation"
OUT.mkdir(exist_ok=True)
ARCHIVED=json.loads((HERE.parent/"dsp-native-audit/ARTIFACTS.json").read_text())["members"]


def accepted(name):
    p=AUDIT/name
    receipt=ARCHIVED[str(p.relative_to(ROOT))]
    if not p.is_file() or p.stat().st_size!=receipt["bytes"] or sha(p)!=receipt["sha256"]:
        raise ValueError(f"Restore the accepted native-audit member {name} via RECOVERY.md")
    return p


def csv(name,frame):
    frame.to_csv(OUT/(name+".csv"),index=False)


def intervals(sums,counts,seed=20261203):
    y=np.asarray(sums,float)
    n=np.asarray(counts,float)
    assert y.shape==n.shape and n.sum()>0
    rng=np.random.default_rng(seed)
    point=y.sum()/n.sum()
    for size in (3,7,14):
        begin=rng.integers(len(n),size=(1999,(len(n)+size-1)//size))
        ids=((begin[:,:,None]+np.arange(size))%len(n)).reshape(len(begin),-1)[:,:len(n)]
        count=n[ids].sum(axis=1)
        draws=y[ids].sum(axis=1)[count>0]/count[count>0]
        lo,hi=np.quantile(draws,[.025,.975])
        yield dict(block=size,value=point,low=lo,high=hi,draws=len(draws))
