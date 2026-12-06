"""Find unresolved race and rearm evidence without consulting model preferences."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"dsp-movement-joint"))
from dataset import CLOCK, KEY, MIN, PERIOD, STAGES, OUT as JOINT, frame, reference, revised_catalog
from trade_input import verified, sha
from study_common import key_of

OUT = JOINT.parent/"joint-clock"
CACHE = OUT/"trade-days"


def starting():
    base = reference()
    old = pd.read_csv(verified(CLOCK/"recovery-ledger.csv","dsp-movement-trade-clock"))
    return revised_catalog(base[base.stage.isin(STAGES)],old)


def main():
    root=HERE.parents[1]
    hashes=json.loads((HERE.parent/"dsp-movement-joint/evidence/input-hashes.json").read_text())
    for name,digest in hashes.items():
        assert sha(root/name)==digest,name
    for name in ("alerts.parquet","outer-races.parquet","net-scores.parquet","tree-scores.parquet","outer-possible.parquet"):
        file=verified(JOINT/name,"dsp-movement-joint")
        hashes[str(file.relative_to(root))]=sha(file)
    (OUT/"input-hashes.json").write_text(json.dumps(hashes,indent=2)+"\n")
    ref = starting()
    old = pd.read_parquet(JOINT/"outer-races.parquet")
    times = old.loc[old.winner.eq(-1),"origin"]
    assert len(times)==3037
    f = frame("outer")
    f = f[f.origin.isin(times)].copy()
    f["parent"] = f.origin//PERIOD*PERIOD
    lookup = ref.set_index(key_of(ref.origin,ref.asset),verify_integrity=True)
    links = []
    for j in (0,1):
        parent = f.parent.to_numpy() + j*PERIOD
        key = key_of(parent,f.asset)
        r = lookup.reindex(key).reset_index(drop=True)
        scope = f[f"bucket{j}"].to_numpy()
        maybe = (scope>=3) & (r.possible_episode_start.eq(True).to_numpy() | (scope==3) | (scope==4))
        for prev in (False,True):
            b = lookup.reindex(key-14*prev).reset_index(drop=True)
            keep = maybe.copy()
            if prev:
                keep &= b.status.eq("unknown").to_numpy() & b.stage.eq(f.stage.to_numpy()).to_numpy()
            else:
                keep &= ~b.exact_cross.eq(True).to_numpy()
            g = pd.DataFrame(dict(warning=f.origin,origin=parent-PERIOD*prev,asset=f.asset,stage=f.stage,
                                  reason="rearm" if prev else f"bucket{j}")).loc[keep]
            links.append(g)
    links = pd.concat(links,ignore_index=True)
    links.to_parquet(OUT/"targets.parquet",index=False)
    w = links.drop_duplicates(KEY)[KEY].merge(ref,on=KEY,how="left",validate="one_to_one")
    names = json.loads((JOINT.parent/"zip-extension/panel/panel.json").read_text())["asset_ids"]
    w["symbol"] = [names[a].split(":")[-1] for a in w.asset]
    w["date"] = pd.to_datetime(w.origin,unit="ms",utc=True).dt.strftime("%Y-%m-%d")
    w["requestable"] = w.anchor_price.gt(0) & w.band_bp.gt(0) & ~w.conflict.eq(True)
    w.to_parquet(OUT/"windows.parquet",index=False)
    print(f"{len(times)} clocks, {len(w)} windows, {w.requestable.sum()} source-eligible",flush=True)
    print(w.groupby(["requestable","status"],dropna=False).size(),flush=True)
    print(w[w.requestable & (w.date>'2026-11-17')].groupby("date").origin.nunique(),flush=True)


if __name__=="__main__":
    main()
