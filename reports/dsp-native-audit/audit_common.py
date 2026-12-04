from pathlib import Path
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"dsp-binance-parity"))
import replay
from common import RT, DAY, MIN, months, sha, pq, blocks
from followup_labels import PREV, ZIP, OUT as PARITY
from cheap import pin

OUT = RT/"dsp-native-audit"
OUT.mkdir(exist_ok=True)
Q = np.array([.5,.8,.95])
TABLE = list(months())
CUT = {tag:c for tag,_,_,c in TABLE}


def split_fit():
    from cheap import setup
    return setup()


def cut_array(f):
    return f.fold.map(CUT).to_numpy(dtype=np.int64)


def ladder(tag, target):
    return pd.read_parquet(PREV/"ladder"/(tag+".parquet"),columns=
        ["origin","asset","fold","arm","feature_eligible","outcome_known","reason","high_vol","y","q0","q1","q2"],
        filters=[("target","==",target)])


def quantiles(frame):
    return frame[["q0","q1","q2"]].to_numpy(dtype=float)


def avg_loss(y,q,levels=Q):
    e=y[:,None]-q
    return np.maximum(e*levels,e*(levels-1)).mean(axis=1)


def daily(f, values, fields=()):
    g=f[list(fields)].reset_index(drop=True).copy()
    g["day"]=f.origin.to_numpy()//DAY
    for k,v in values.items():
        g[k]=v
    return g.groupby([*fields,"day"],observed=True).mean().reset_index()


def score_dates(f, fields, metrics):
    details=daily(f,{x:f[x].to_numpy() for x in metrics},fields)
    rows=[]
    for keys,g in details.groupby(list(fields),sort=False,observed=True):
        if not isinstance(keys,tuple):
            keys=(keys,)
        for k in metrics:
            x=g.set_index("day")[k].dropna()
            if x.empty:
                continue
            d=dict(zip(fields,keys),metric=k,value=x.mean(),days=len(x))
            rows.extend([dict(d,**z) for z in blocks(x.reindex(np.arange(x.index.min(),x.index.max()+1)).to_numpy())] or [d])
    return pd.DataFrame(rows)


def write_csv(name,f):
    f.to_csv(OUT/(name+".csv"),index=False)
