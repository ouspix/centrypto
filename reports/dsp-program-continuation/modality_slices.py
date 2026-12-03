"""Post-fit fixed history/support and clock provenance slices on common losses."""
import numpy as np
import pandas as pd
from common import OUT,RT,HERE,DAY,MIN,attempt,months,panel
from data import GROUPS

def run():
    p=panel()
    base=pd.read_parquet(RT/"november-gap/boundary/dataset/bars.parquet",
        columns=["instrument_id","timestamp","available_at"])
    base["origin"]=base.timestamp+5*MIN
    base["asset"]=pd.Categorical(base.instrument_id,categories=p["coins"]).codes
    base["late_stamp"]=base.available_at>base.origin
    first=np.argmax(p["active"],axis=0)
    assert p["active"].any(axis=0).all()
    starts=p["origin"][first]
    detail=[]
    for tag,a,b,c in months():
        f=pd.read_parquet(OUT/"modalities"/(tag+".parquet"))
        q=f.pivot(index=["origin","asset"],columns="arm",values="loss").reset_index()
        q=q.merge(base[["origin","asset","late_stamp"]],how="left",on=["origin","asset"],validate="one_to_one")
        q["day"]=q.origin//DAY
        q["history"]=np.where(q.origin-starts[q.asset.to_numpy()]<180*DAY,"less_than_180_calendar_days","at_least_180_calendar_days")
        q["clock"]=q.late_stamp.map({True:"after_close_stamp",False:"at_close_or_earlier"}).fillna("no_matching_bar")
        for group in GROUPS:
            for ref,challenger in [(group+"_mask",group+"_value"),("drop_"+group,"joint")]:
                q["gain"]=q[ref]-q[challenger]
                for dim in ("history","clock"):
                    for k,g in q.dropna(subset=["gain"]).groupby(dim):
                        d=g.groupby("day").gain.mean()
                        detail.append(dict(fold=tag,ref=ref,arm=challenger,dimension=dim,level=k,n=len(g),days=len(d),gain=d.mean()))
    pd.DataFrame(detail).to_csv(HERE/"evidence/modality-history-clocks.csv",index=False)

if __name__=="__main__":
    with attempt("MODALITY_CLOCK_HISTORY_SLICES"):
        run()
