"""Replay the seven sealed historical folds. Run from repository root with native threads capped."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from scipy.optimize import minimize
from scipy.special import expit, logit
from sklearn.ensemble import HistGradientBoostingClassifier
from threadpoolctl import threadpool_limits
from history import (ROOT, RUN, MIN, DAY, CUTOFF, CHANNELS, CLASSES, EXCLUSIONS, load_panel,
                     features, build_targets, asof_labels)

DIR = Path(__file__).resolve().parent
OUT = RUN / "direction"


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(2**20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_seal(corrections, destination):
    for line in (DIR/"seal.sha256").read_text().splitlines():
        expected, path = line.split(maxsplit=1)
        if digest(ROOT/path) != expected:
            raise ValueError(f"sealed file changed: {path}")
    manifest = json.loads((DIR.parent/"data/frozen-inputs.json").read_text())["files"]
    for raw in ("minute-checks.parquet", "raw/vps-minutes.parquet", "raw/recorder-minutes.parquet"):
        path = Path(".runtime/dsp-v3/november-gap")/raw
        if digest(ROOT/path) != manifest[str(path)]["sha256"]:
            raise ValueError(f"source receipt ledger changed: {path}")
    patch_hash = digest(corrections)
    accepted = (DIR/"accepted-minutes.sha256").read_text().split()[0]
    if patch_hash != accepted:
        raise ValueError("unapproved historical label tape")
    seal_file = destination/"outcome-correction.sha256"
    text = f"{patch_hash}  {corrections.relative_to(ROOT)}\n"
    if seal_file.exists() and seal_file.read_text() != text:
        raise ValueError("adjudicated minute patch changed after freeze")
    seal_file.write_text(text)


def utc_ms(t):
    return int(pd.Timestamp(t).value//10**6)


def months():
    for outer in pd.date_range("2026-05-01", "2026-11-01", freq="MS", tz="UTC"):
        yield (outer.strftime("%Y-%m"), utc_ms(outer-pd.offsets.MonthBegin()),
               utc_ms(outer), utc_ms(outer+pd.offsets.MonthBegin()))


def parameters(values, mask=None):
    if mask is None:
        mean, sd = np.mean(values, axis=0, dtype=np.float64), np.std(values, axis=0, dtype=np.float64)
    else:
        mean = np.array([x[m].mean(dtype=np.float64) if m.any() else 0 for x,m in zip(values.T,mask.T)])
        sd = np.array([x[m].std(dtype=np.float64) if m.any() else 1 for x,m in zip(values.T,mask.T)])
    return mean, np.where(sd > 0, sd, 1)


def activity_design(raw, mask, vol, fraction, assets, rows, scales):
    mean, sd = scales
    x = np.where(mask[rows], np.clip((raw[rows]-mean)/sd,-10,10), 0).astype("float32")
    return np.column_stack((np.log1p(vol[rows]).astype("float32"), x, fraction[rows],
                            np.eye(14, dtype="float32")[assets[rows]]))


def signed_design(signed, assets, rows, mean, sd):
    return np.clip((signed[rows]-mean[assets[rows]])/sd[assets[rows]], -3, 3)


def fit_side(x, y, offset):
    def objective(b):
        linear = offset + x@b
        return (np.mean(np.logaddexp(0, linear)-y*linear) + .5*b@b,
                x.T@(expit(linear)-y)/len(y) + b)
    opt = minimize(objective, np.zeros(2), method="L-BFGS-B", jac=True, bounds=[(-.1,.1)]*2,
                   options={"ftol":1e-14, "gtol":1e-10,"maxiter":200})
    if not opt.success:
        raise RuntimeError(opt.message)
    return opt.x


def side(prior, delta, multiplier):
    return prior.copy() if multiplier == 0 else expit(logit(prior)+multiplier*delta)


def day_loss(origin, error):
    _, group = np.unique(origin//DAY, return_inverse=True)
    return float((np.bincount(group, weights=error)/np.bincount(group)).mean())


def run(correction, destination):
    destination.mkdir(parents=True, exist_ok=True)
    verify_seal(correction, destination)
    p = load_panel()
    signed, vol, reason = features(p)
    targets = build_targets(p, vol, correction, destination)
    n = len(p["coins"])
    origin = np.repeat(p["origin"], n)
    assets = np.tile(np.arange(n, dtype="int8"), len(p["origin"]))
    signed = signed.reshape(-1, 2)
    vol, reason = vol.ravel(), reason.ravel()
    eligible = reason == 0
    targets = {k:v.ravel() for k,v in targets.items()}
    end = origin + 61*MIN
    raw = p["values"].reshape(-1,27)[:, CHANNELS].T.copy(order="C").T
    mask = p["observed"].reshape(-1,27)[:, CHANNELS].T.copy(order="C").T
    fraction = p["observed"].mean(axis=-1, dtype=np.float32).ravel()
    def labels(cut):
        return asof_labels(targets["raw_outcome"], targets["prefix_ready"], end, eligible, cut)
    def common(rows):
        return dict(origin=origin[rows], input_cutoff=origin[rows]+1000,
                    coin=pd.Categorical.from_codes(assets[rows],p["coins"]), eligible=eligible[rows],
                    exclusion=pd.Categorical.from_codes(reason[rows],EXCLUSIONS),
                    signed_5m_bp=np.where(reason[rows]==0,signed[rows,0],np.nan),
                    signed_15m_bp=np.where(reason[rows]==0,signed[rows,1],np.nan),
                    observed_fraction=fraction[rows], volatility=vol[rows], deadline=end[rows],
                    **{k:v[rows] for k,v in targets.items() if k != "raw_outcome"})
    full = np.arange(len(origin))
    frame = pd.DataFrame(common(full))
    frame["outcome_at_archive_cutoff"] = pd.Categorical.from_codes(labels(CUTOFF), CLASSES)
    frame.to_parquet(destination/"opportunities.parquet", compression="zstd", index=False)
    del frame
    stats = []
    pred_tmp = destination/"predictions.partial.parquet"
    with_writer = None
    try:
        for tag, fit_cut, inner_cut, outer_cut in months():
            fit = np.flatnonzero(eligible & (origin < fit_cut))
            inner_y = labels(inner_cut)
            inner = np.flatnonzero((origin>=fit_cut) & (origin<inner_cut) & (inner_y<2))
            outer = np.flatnonzero((origin>=inner_cut) & (origin<outer_cut))
            expected = (outer_cut-inner_cut)//(5*MIN)*n
            if len(outer) != expected or not len(inner):
                raise ValueError("missing scheduled fold origins or empty inner side labels")
            y = labels(fit_cut)
            known = fit[y[fit]<=3]
            resolved = fit[y[fit]<2]
            mean, sd, q75 = np.zeros((n,2)), np.ones((n,2)), np.full(n,np.nan)
            for i in range(n):
                subset = fit[assets[fit] == i]
                if len(subset):
                    mean[i], sd[i] = parameters(signed[subset])
                    q75[i] = np.quantile(vol[subset], .75)
            scales = parameters(raw[fit], mask[fit])
            prior = (np.bincount(assets[resolved], y[resolved]==0, minlength=n)+5)/(np.bincount(assets[resolved],minlength=n)+10)
            def design(rows):
                return activity_design(raw,mask,vol,fraction,assets,rows,scales)
            def xs(rows):
                return signed_design(signed,assets,rows,mean,sd)
            coeff = fit_side(xs(resolved), (y[resolved]==0).astype(float), logit(prior[assets[resolved]]))
            delta = xs(inner)@coeff
            losses = [day_loss(origin[inner], (side(prior[assets[inner]],delta,s)-(inner_y[inner]==0))**2)
                      for s in (0., .5, 1.)]
            mult = [0.,.5,1.][int(np.argmin(losses))]
            head = HistGradientBoostingClassifier(max_iter=45,max_leaf_nodes=15,min_samples_leaf=160,
                l2_regularization=1,early_stopping=False,random_state=17)
            head.fit(design(known), np.where(y[known]<2,0,y[known]-1))
            bundle = dict(coins=p["coins"], mean=mean,sd=sd,activity_scales=scales,prior=prior,coeff=coeff,
                          multiplier=mult, head=head, high_vol_threshold=q75, fit_exclusive_ms=fit_cut,
                          inner_exclusive_ms=inner_cut,outer_exclusive_ms=outer_cut)
            path = destination/f"fit-{tag}.joblib"
            joblib.dump(bundle,path,compress=3)
            # All fitted quantities and the frozen model are durable before outer prediction.
            forecastable = eligible[outer]
            ix = outer[forecastable]
            probs = np.full((len(outer),6), np.nan)
            probs[forecastable,0] = .5
            probs[forecastable,1] = prior[assets[ix]]
            probs[forecastable,2] = side(prior[assets[ix]], xs(ix)@coeff,mult)
            activity = np.zeros((len(ix),3))
            activity[:,head.classes_] = head.predict_proba(design(ix))
            probs[forecastable,3:] = activity
            frame = pd.DataFrame(common(outer))
            frame["fold"] = tag
            frame["outcome"] = pd.Categorical.from_codes(labels(outer_cut)[outer],CLASSES)
            frame["full_hour"] = ((targets["observed_minutes"][outer]==60) &
                                  (targets["full_ready"][outer]<outer_cut) & (end[outer]<outer_cut))
            frame["high_vol"] = vol[outer] >= q75[assets[outer]]
            for j,name in enumerate(("neutral","prior","adjusted","hit","neither_p","ambiguous_p")):
                frame[name] = probs[:,j]
            table = pa.Table.from_pandas(frame,preserve_index=False)
            if with_writer is None:
                with_writer = pq.ParquetWriter(pred_tmp, table.schema, compression="zstd")
            with_writer.write_table(table)
            stats.append(dict(fold=tag, fit_first_origin=int(origin[0]),fit_exclusive=fit_cut,
                inner_exclusive=inner_cut,outer_exclusive=outer_cut,fit_eligible=len(fit),
                fit_activity=len(known), fit_side=len(resolved), inner_side=len(inner), outer_origins=len(outer)//n,
                outer_contracts=len(outer), outer_forecastable=len(ix), beta_5m=coeff[0], beta_15m=coeff[1],
                inner_brier_0=losses[0],inner_brier_half=losses[1],inner_brier_one=losses[2],
                multiplier=mult,model_sha256=digest(path)))
            print(tag, "frozen and replayed", flush=True)
    finally:
        if with_writer is not None:
            with_writer.close()
    pd.DataFrame(stats).to_csv(destination/"folds.csv",index=False)
    os.replace(pred_tmp, destination/"predictions.parquet")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corrections",type=Path, default=RUN/"economics/minute-corrections.parquet")
    parser.add_argument("--output",type=Path, default=OUT,help="Separate destination for a repeatability check")
    args = parser.parse_args()
    with threadpool_limits(limits=3):
        run(args.corrections.resolve(),args.output.resolve())
