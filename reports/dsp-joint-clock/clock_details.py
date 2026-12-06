"""Look for a precise first millisecond even when a short warning is already proved."""
import argparse
import pandas as pd
from plan import KEY, OUT
import blocks
from joint_replay import adjudicated


def plan():
    parent=OUT/"blocks"
    dest=OUT/"short-clock-blocks"
    dest.mkdir(exist_ok=True)
    file=dest/"requests.parquet"
    if not file.exists():
        ts=pd.read_parquet(OUT/"timestamps.parquet")
        target=ts[ts.targeted & ts.short & ts.first_ms.isna()]
        links=pd.read_parquet(OUT/"targets.parquet")
        keys=links[links.warning.isin(target.origin)][KEY].drop_duplicates()
        a=adjudicated("final")
        w=keys.merge(a.loc[~a.accepted,KEY],on=KEY).merge(pd.read_parquet(OUT/"windows.parquet"),on=KEY)
        previous=pd.read_parquet(parent/"requests.parquet")[KEY]
        k=pd.MultiIndex.from_frame(w[KEY])
        w=w[~k.isin(pd.MultiIndex.from_frame(previous))].copy()
        i=w.first_hit_mask.map({1:0,2:1,4:2,8:3,16:4}).fillna(-1).astype(int)
        w["begin"]=w.origin+i.clip(lower=0)*blocks.MIN
        w["end"]=w.begin+i.lt(0).map({True:blocks.PERIOD,False:blocks.MIN})
        w.to_parquet(file,index=False)
    return dest


def fetch():
    blocks.DEST=plan()
    blocks.fetch()


def validate():
    blocks.DEST=OUT/"short-clock-blocks"
    blocks.validate_blocks(OUT/"short-refinements.parquet")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("step",choices=["plan","fetch","validate"])
    {"plan":plan,"fetch":fetch,"validate":validate}[p.parse_args().step]()
