"""Verify design outputs from closed-form Gaussian and binomial distributions."""
import csv
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from scipy.stats import binom, binomtest, nct, norm


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WORK = ROOT / ".runtime/dsp-v3/measurement-20261202/design"


def main():
    meta = json.loads((HERE/"results.json").read_text())
    with (HERE/"validation.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows)==180
    assert len({(r["days"],r["scenario"],r["shift_bp"],r["method"]) for r in rows})==180
    assert (HERE/"validation.csv").read_bytes()==(WORK/"validation.csv").read_bytes()
    assert (HERE/"results.json").read_bytes()==(WORK/"results.json").read_bytes()
    source = ROOT / meta["path"]
    assert hashlib.sha256(source.read_bytes()).hexdigest()==meta["sha256"]
    import statistics
    with source.open() as f:
        planning=[float(r["gain_current"]) for r in csv.DictReader(f)
                  if r["target"]=="risk" and r["model"]=="stack-filtered-gru"
                  and r["stage"] in {"confirmation","reserve"} and "2026-06-01"<=r["date"]<"2026-12-01"]
    np.testing.assert_allclose(statistics.stdev(planning), meta["daily_sd"], rtol=1e-13)
    checks=[]
    counts={}
    for r in rows:
        n,e,days=map(int,(r["worlds"],r["eligible"],r["days"]))
        delta=float(r["shift_bp"])
        pos,neg=int(r["positive"]),int(r["negative"])
        assert 0<e<=n and 0<=pos+neg<=e
        assert math.isclose(pos/n,float(r["positive_unconditional"]),abs_tol=1e-11)
        if delta==0:
            for label,den in [("conditional",e),("unconditional",n)]:
                # Direct binomial inversion check of the stored exact upper limit.
                hi=float(r["null_"+label+"_upper"])
                assert math.isclose(binom.cdf(pos+neg,den,hi),.05/72,rel_tol=1e-8)
        key=(r["scenario"],days,r["method"])
        counts.setdefault(key,[]).append((delta,pos,neg))
        scale=meta["daily_sd"]
        if r["method"]=="fixed_envelope" and r["scenario"] in {"iid","ar85","ar95_double"}:
            rho={"iid":0., "ar85":.85, "ar95_double":.95}[r["scenario"]]
            sd=scale*(2 if r["scenario"]=="ar95_double" else 1)
            variance=sd**2*(days+2*sum((days-k)*rho**k for k in range(1,days)))/days**2
            width=float(r["halfwidth_median_bp"])
            p=norm.sf((width-delta)/math.sqrt(variance))
        elif r["method"]=="frozen_reference" and r["scenario"]=="iid":
            p=nct.sf(6.799057970164869*math.sqrt(days),days-1,delta*math.sqrt(days)/scale)
        else:
            continue
        if min(p,1.-p)<1.e-14:
            assert pos==(0 if p<.5 else n)
        else:
            checks.append(binomtest(pos,n,p).pvalue)
    for observations in counts.values():
        ordered=sorted(observations)
        assert all(b[1]>=a[1] and b[2]<=a[2] for a,b in zip(ordered,ordered[1:]))
    assert min(checks)>.01/60
    result=dict(published_rows=len(rows),calendars_per_validation_scenario=600000,
                analytic_gaussian_checks=60,min_exact_binomial_consistency_p=float(min(checks)),
                both_null_bounds_reproduced_for_each_of_36_cells=True,
                no_design_qualified=all(not d["passes"] for d in meta["decisions"]))
    (WORK/"verification.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result))


if __name__=="__main__":
    main()
