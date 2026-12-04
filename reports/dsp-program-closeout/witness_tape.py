"""Materialize only the sparse hypothetical stress additions, never into market bars."""
from overlap import R,tape,gated,witness,panel,pq
import numpy as np
import pandas as pd

def run():
    p=panel()
    start,base,a=tape(p)
    g,_=gated(base,a)
    data=[]
    for orientation in (1,-1):
        m,n=witness(base,a,g,orientation)
        ix,asset=np.nonzero((base["available_at"]==0)&(m["available_at"]>0))
        assert len(ix)==n
        x=pd.DataFrame(dict(scenario="high_earliest" if orientation==1 else "high_latest",
            instrument=np.asarray(p["coins"])[asset],minute=start+60_000*ix,kind="hypothetical_ohlc_sensitivity",
            assumed_ready=m["available_at"][ix,asset],**{k:m[k][ix,asset] for k in ("open","high","low","close")}))
        assert not x.duplicated(["instrument","minute"]).any()
        data.append(x)
    pq(pd.concat(data,ignore_index=True),R/"hypothetical-ohlc-witnesses.parquet")
if __name__=="__main__":
    run()
