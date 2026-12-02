"""Bounded precision design. All inputs are historical or simulated."""
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import platform
import time

import numpy as np
import pandas as pd
import scipy
from scipy.signal import lfilter
from scipy.stats import beta


ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
WORK = ROOT / ".runtime/dsp-v3/measurement-20261202/design"
SOURCE = Path(".runtime/dsp-v3/zip-extension/results/daily.csv")
MODELS = ("iid", "ar85", "ar95_double", "heavy_week", "regime", "informative_outage")
DAYS = (57, 180, 365)
DELTAS = (0., .005, .012, .05, .50)
N_CAL = 300_000
N_VAL = 600_000
BATCH = 1_000
ALPHA = .05 / (23 * 24) / 4
REFERENCE = 6.799057970164869
NULL_TAIL = .05 / (2 * 3 * 6 * 2)


def planning():
    digest = sha256((ROOT / SOURCE).read_bytes()).hexdigest()
    declared = json.loads((ROOT / SOURCE.parents[1] / "manifest.json").read_text())["files"][str(SOURCE)]
    if digest != declared:
        raise ValueError("Planning data differs from historical archive")
    frame = pd.read_csv(ROOT / SOURCE)
    selected = frame[(frame.model == "stack-filtered-gru") & (frame.target == "risk")
                     & frame.stage.isin(["confirmation", "reserve"])
                     & frame.date.between("2026-06-01", "2026-11-30")].sort_values("date")
    gain = selected.gain_current
    expected = pd.date_range("2026-06-01", "2026-11-30").strftime("%Y-%m-%d")
    if selected.date.duplicated().any() or not np.isfinite(gain).all() or len(gain) < 2:
        raise ValueError("Ambiguous daily gain or no historical noise scale")
    rule = ROOT / "reports/dsp-continuation-2026-12-02/evidence/inference-rule.json"
    assert json.loads(rule.read_text())["critical"] == REFERENCE
    return dict(path=str(SOURCE), sha256=digest, observations=len(gain),
                cutoff_exclusive="2026-12-01T00:00:00Z", min_date=selected.date.min(),
                max_date=selected.date.max(), missing_dates=sorted(set(expected)-set(selected.date)),
                score_units="basis points of quantile loss", daily_sd=float(gain.std(ddof=1)),
                development_mean=float(gain.mean()), stage_sd=selected.groupby("stage").gain_current.std().to_dict(),
                protocol_sha256=sha256((HERE/"PROTOCOL.md").read_bytes()).hexdigest(),
                calib_seed=16281000, validation_seed=26492000, batch=BATCH, alpha=ALPHA,
                python=platform.python_version(), numpy=np.__version__, scipy=scipy.__version__)


def sample(rng, model, batch):
    n = DAYS[-1]
    lost = None
    if model == "regime":
        switch = rng.random((batch, n+64)) < .025
        sign = rng.choice([-1., 1.], size=(batch, 1)) * (1.-2.*(np.cumsum(switch,axis=1) % 2))
        observed = .75*(sign[:, -n:] + rng.standard_normal((batch, n)))
    elif model == "heavy_week":
        z = rng.standard_t(4, size=(batch,n+64)) / np.sqrt(2.)
        vol = rng.choice([.5, 1.5], size=(batch,(n+64+6)//7)) / np.sqrt(1.25)
        z *= np.repeat(vol, 7, axis=1)[:, :n+64]
        observed = lfilter([np.sqrt(1.-.65**2)], [1.,-.65], z, axis=1)[:, -n:]
    else:
        rho = {"iid":0., "ar85":.85, "ar95_double":.95, "informative_outage":.85}[model]
        z = rng.standard_normal((batch, n))
        z[:,0] /= np.sqrt(1.-rho**2)
        observed = lfilter([np.sqrt(1.-rho**2)], [1.,-rho], z, axis=1)
        if model == "ar95_double":
            observed *= 2.
        if model == "informative_outage":
            hard = observed < -.5
            lost = hard & (rng.random((batch,n)) < .01)
            observed += hard * (6.*13/288)
    for days in DAYS:
        values = observed[:, :days]
        ok = ~lost[:, :days].any(axis=1) if lost is not None else np.ones(batch, bool)
        sd = values.std(ddof=1,axis=1)
        yield days, values.mean(axis=1), sd, ok & (sd > 0)


def worker(task):
    phase, index, s, w = task
    rng = np.random.default_rng((16281000 if phase == "calibration" else 26492000)+index)
    model = MODELS[index]
    upper = np.zeros(3)
    eligible = np.zeros(3, dtype=int)
    # Keep eligible per-calendar margins for precision summaries; scores aren't persisted.
    margins = {d:[] for d in DAYS}
    counts = np.zeros((3,2,len(DELTAS),2), dtype=np.int64)
    n = N_CAL if phase == "calibration" else N_VAL
    for _ in range(n//BATCH):
        for i,(d, mu, sd, ok) in enumerate(sample(rng, model, BATCH)):
            eligible[i] += ok.sum()
            mu, sd = mu[ok], sd[ok]
            if not len(mu):
                continue
            if phase == "calibration":
                upper[i] = max(upper[i], np.abs(mu).max())
                continue
            half = REFERENCE * sd * s
            margins[d].append(half)
            for k, band in enumerate((half, w[i]*s)):
                for j,delta in enumerate(DELTAS):
                    val = mu*s+delta
                    counts[i,k,j,0] += (val > band).sum()
                    counts[i,k,j,1] += (val < -band).sum()
    if phase == "calibration":
        return dict(model=model, eligible=eligible.tolist(), max_abs=upper.tolist())
    rows = []
    for i,d in enumerate(DAYS):
        ne = int(eligible[i])
        m = np.concatenate(margins[d])
        for k,method in enumerate(("frozen_reference","fixed_envelope")):
            x = m if k == 0 else np.full(ne, w[i]*s)
            for j,delta in enumerate(DELTAS):
                pos, neg = map(int, counts[i,k,j])
                rows.append(dict(scenario=model, days=d, method=method, shift_bp=delta,
                                 worlds=n, eligible=ne, positive=pos, negative=neg,
                                 width_ok=int((x<=.010).sum()), halfwidth_median_bp=float(np.median(x)),
                                 halfwidth_p90_bp=float(np.quantile(x,.9)), seed=26492000+index))
    return rows


def limits(k, n, tail):
    return (beta.ppf(tail,k,n-k+1) if k else 0.,
            beta.ppf(1-tail,k+1,n-k) if k<n else 1.)


def finish(frame):
    records=[]
    for row in frame.to_dict("records"):
        n,e,p = row["worlds"],row["eligible"],row["positive"]
        row["eligibility"] = e/n
        row["eligibility_lo"],row["eligibility_hi"] = limits(e,n,.025)
        row["precise_given_eligible"] = row["width_ok"]/e
        row["precise_lo"],row["precise_hi"] = limits(row["width_ok"],e,.025)
        for label,den in (("conditional",e),("unconditional",n)):
            row["positive_"+label]=p/den
            lo,hi=limits(p,den,.025)
            row["positive_"+label+"_lo"],row["positive_"+label+"_hi"]=lo,hi
            if row["shift_bp"]==0:
                total=p+row["negative"]
                row["null_"+label]=total/den
                row["null_"+label+"_upper"]=limits(total,den,NULL_TAIL)[1]
        records.append(row)
    return pd.DataFrame(records)


def main():
    started=time.monotonic()
    WORK.mkdir(exist_ok=True,parents=True)
    meta=planning()
    recorded=(WORK/"protocol.sha256").read_text().split()[0]
    if meta["protocol_sha256"] != recorded:
        raise ValueError("Protocol changed after sealing")
    with ProcessPoolExecutor(max_workers=2) as pool:
        tasks=[("calibration",i,meta["daily_sd"],None) for i in range(len(MODELS))]
        calib=list(pool.map(worker,tasks))
        scales=1.15*np.max([r["max_abs"] for r in calib],axis=0)
        tasks=[("validation",i,meta["daily_sd"],scales) for i in range(len(MODELS))]
        validated=finish(pd.DataFrame([row for result in pool.map(worker,tasks) for row in result]))
    null=validated[validated.shift_bp==0]
    decisions=[]
    for (days,method),g in null.groupby(["days","method"]):
        ceiling=float(g[["null_conditional_upper","null_unconditional_upper"]].max().max())
        eligibility=float(g.eligibility_lo.min())
        precision=float(g.precise_lo.min())
        decisions.append(dict(days=int(days),method=method,worst_null_upper=ceiling,
                              worst_eligibility_lower=eligibility,worst_precision_lower=precision,
                              passes=bool(ceiling<=ALPHA and eligibility>=.9 and precision>=.8)))
    meta.update(calibration=calib, duration_order=list(DAYS), halfwidth_scales=scales.tolist(),
                validation_worlds_per_model=N_VAL, calibration_worlds_per_model=N_CAL,
                null_family_cells=72, null_mc_zero_failures_minimum=int(np.ceil(np.log(NULL_TAIL)/np.log1p(-ALPHA))),
                decisions=decisions, wall_seconds=time.monotonic()-started)
    for directory in (WORK,HERE):
        validated.to_csv(directory/"validation.csv",index=False,float_format="%.12g")
        (directory/"results.json").write_text(json.dumps(meta,indent=2,allow_nan=False)+"\n")
    print(json.dumps(decisions,indent=2),flush=True)


if __name__=="__main__":
    main()
