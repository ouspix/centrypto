"""Replay stored outer probabilities using only historical features and the sealed monthly fit."""
import argparse
import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from history import RUN, ROOT, CHANNELS, load_panel, features
from walk import months, digest, activity_design, signed_design, side


def replay(month, output):
    p=load_panel()
    signed,vol,reason=features(p)
    records=[]
    archive=RUN/"direction"
    fits=pd.read_csv(archive/"folds.csv").set_index("fold")
    for tag,fit_cut,inner_cut,outer_cut in months():
        if month and month!=tag:
            continue
        model=archive/f"fit-{tag}.joblib"
        if digest(model)!=fits.loc[tag,"model_sha256"]:
            raise ValueError(f"saved model changed in {tag}")
        fit=joblib.load(model)
        if fit["coins"]!=p["coins"] or fit["fit_exclusive_ms"]!=fit_cut or fit["inner_exclusive_ms"]!=inner_cut:
            raise ValueError("unknown pipeline or fitting partition")
        t,a=np.nonzero((reason==0) & ((p["origin"]>=inner_cut)&(p["origin"]<outer_cut))[:,None])
        mask=p["observed"][t,a]
        x=p["values"][t,a][:,CHANNELS]
        ix=np.arange(len(t))
        act=activity_design(x,mask[:,CHANNELS],vol[t,a],mask.mean(axis=1,dtype=np.float32),a,ix,fit["activity_scales"])
        h=fit["head"]
        three=np.zeros((len(a),3));three[:,h.classes_]=h.predict_proba(act)
        prior=fit["prior"][a]
        adjust=side(prior,signed_design(signed[t,a],a,ix,fit["mean"],fit["sd"])@fit["coeff"],fit["multiplier"])
        frame=pd.DataFrame(dict(origin=p["origin"][t],coin=np.asarray(p["coins"])[a],
                                  neutral=.5,prior=prior,adjusted=adjust,hit=three[:,0],neither_p=three[:,1],ambiguous_p=three[:,2]))
        if output:
            output.mkdir(parents=True,exist_ok=True)
            frame.to_parquet(output/f"forecasts-{tag}.parquet",index=False)
        old=pd.read_parquet(archive/"predictions.parquet",columns=["eligible",*frame.columns],filters=[("fold","==",tag)])
        old=old.loc[old.eligible]
        np.testing.assert_array_equal(frame.origin.to_numpy(),old.origin.to_numpy())
        np.testing.assert_array_equal(frame.coin.to_numpy(),old.coin.to_numpy())
        diff=(frame.iloc[:,2:].to_numpy()-old[frame.columns[2:]].to_numpy())
        np.testing.assert_allclose(diff,0.,atol=2e-15,rtol=0.)
        records.append(dict(fold=tag,rows=len(a),max_abs_probability_error=float(np.abs(diff).max())))
    if not records:
        raise ValueError("unknown month")
    return records


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month",help="YYYY-MM, default all outer folds")
    parser.add_argument("--write-forecasts",type=Path)
    args=parser.parse_args()
    with threadpool_limits(limits=3):
        records=replay(args.month,args.write_forecasts)
    print(json.dumps(records,indent=2))
