"""Frozen decisions and native outcome sources for the trading replay."""
import hashlib
import json
from pathlib import Path
import sys
import pandas as pd
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RT = ROOT/".runtime/dsp-v3"
OUT = RT/"warning-backtest"
ISSUANCE = RT/"warning-issuance"
MIN = 60000
HOUR = 60*MIN
FIVE = 5*MIN
CUTOFF = int(pd.Timestamp("2026-12-01T07:40:00Z").timestamp()*1000)
SYMBOLS = pd.read_csv(HERE.parent/"dsp-movement-joint/evidence/roster.csv").set_index("asset").permanent_id
sys.path.insert(0,str(HERE.parent/"dsp-joint-clock"))
sys.path.insert(0,str(HERE.parent/"dsp-movement-trade-clock"))
sys.path.insert(0,str(HERE.parent/"dsp-movement-scaling"))
sys.path.insert(0,str(HERE.parent/"dsp-movement-precursors"))
from trade_input import verified
from exact_replay import CANDLES, NATIVE, checked_patch

BASE = RT/"crypto-roster-14"
FUNDING = BASE/"dataset/funding.parquet"


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file,"sha256").hexdigest()


def calls():
    accepted=json.loads((HERE.parent/"dsp-warning-issuance/evidence/archive-hashes.json").read_text())
    assert sha(NATIVE)==accepted[str(NATIVE.relative_to(ROOT))]
    patch=checked_patch()
    hashes={str(p.relative_to(ROOT)):sha(p) for p in (NATIVE,patch,FUNDING)}
    groups=[]
    for panel,expect in (("outer",(5098,2484)),("transfer",(1472,701))):
        files={}
        for name in ("calls","issuance"):
            path=verified(ISSUANCE/f"{panel}-{name}.parquet","dsp-warning-issuance")
            hashes[str(path.relative_to(ROOT))]=sha(path)
            files[name]=pd.read_parquet(path)
        key=["origin","asset","stage"]
        wanted=files["calls"].query("arm=='network'")
        mask=files["issuance"].query("arm=='network' and policy=='score' and target==50")[key+["issued"]]
        g=wanted[key+["pred_side","confidence"]].merge(mask,on=key,validate="one_to_one")
        g=g.rename(columns={"issued":"stronger"})
        g["panel"]=panel
        g["instrument_id"]=g.asset.map(SYMBOLS)
        g["symbol"]=g.instrument_id.str.rsplit(":",n=1).str[-1]
        g["side"]=np.where(g.pred_side.eq(1),1,-1)
        assert not g.origin.duplicated().any()
        assert (len(g),int(g.stronger.sum()))==expect and g.instrument_id.notna().all()
        assert (g.origin+FIVE+MIN<=CUTOFF).all()
        groups.append(g)
    f=pd.concat(groups,ignore_index=True).sort_values(["panel","origin"])
    f.to_parquet(OUT/"alerts.parquet",index=False)
    (OUT/"input-hashes.json").write_text(json.dumps(hashes,indent=2)+"\n")
    return f


def endpoints(f):
    windows=[]
    for leg,off in (("entry",0),("exit",FIVE)):
        g=f[["panel","origin","instrument_id","symbol","asset"]].rename(columns={"origin":"signal"})
        g=g.assign(leg=leg,minute=g.signal+off)
        g["origin"]=g.minute//FIVE*FIVE
        g["date"]=pd.to_datetime(g.origin,unit="ms",utc=True).dt.strftime("%Y-%m-%d")
        windows.append(g)
    p=pd.concat(windows,ignore_index=True).drop_duplicates(["minute","instrument_id"])
    p.to_parquet(OUT/"endpoint-keys.parquet",index=False)
    return p


def minutes(start,end):
    cols=["instrument_id","timestamp",*CANDLES]
    filters=[("timestamp",">=",int(start)),("timestamp","<=",int(end)),("instrument_id","in",SYMBOLS.tolist())]
    d=pd.read_parquet(NATIVE,columns=cols,filters=filters)
    fix=pd.read_parquet(checked_patch(),columns=cols,filters=filters)
    k=["instrument_id","timestamp"]
    assert not d.duplicated(k).any() and not fix.duplicated(k).any()
    d=d.set_index(k)
    x=fix.set_index(k)
    d.update(x)
    d=pd.concat([d,x.loc[~x.index.isin(d.index)]]).reset_index()
    return d


if __name__=="__main__":
    OUT.mkdir(exist_ok=True,parents=True)
    endpoints(calls())
