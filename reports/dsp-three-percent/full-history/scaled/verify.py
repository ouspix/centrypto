"""Recompute sampled widths, first-touch paths, scores and cohort counts independently."""
import json

import numpy as np
import pandas as pd
from scaled_data import ar, WORK, EVIDENCE, HORIZONS, MISSING, check
from scaled_forecast import forecast


def verify():
    check()
    rng = np.random.default_rng(59)
    orig = ar.read("origin",ar.DENSE)
    join = ar.ix(ar.MAY)
    widths = np.load(WORK/"width.npy",mmap_mode="r")
    codes = np.load(WORK/"outcome.npy",mmap_mode="r")
    active = ar.read("active")
    count = 0
    for coin in range(len(ar.COINS)):
        ready = ar.read("native-available_at",ar.DENSE)[:join,coin]
        mask = (ready>0)&(ready<=orig[:join]+ar.MIN+1000)
        def prices(key):
            return np.r_[np.where(mask,ar.read("native-"+key,ar.DENSE)[:join,coin],np.nan),
                         ar.read(key,ar.LATER)[:,coin]]
        close,hi,lo = (prices(k) for k in ("close","high","low"))
        ph,pl = (ar.read(k,ar.LATER)[:,coin] for k in ("posthigh","postlow"))
        for j,h in enumerate(HORIZONS):
            exposed = np.flatnonzero(active[:,coin] & (np.arange(len(close))>h))
            for t in rng.choice(exposed,180,replace=False):
                samples = close[t-h-1:t]
                dx = np.diff(np.log(samples))
                width = 5 * np.linalg.norm(dx)
                if not np.isfinite(width) or width==0:
                    assert np.isnan(widths[t,coin,j]) and codes[t,coin,j]==MISSING
                    count += 1
                    continue
                np.testing.assert_allclose(widths[t,coin,j],width,rtol=1e-6)
                upper,lower = samples[-1]*(1+width),samples[-1]*(1-width)
                upper = np.nextafter(np.nextafter(upper,-np.inf),-np.inf)
                lower = np.nextafter(np.nextafter(lower,np.inf),np.inf)
                direct = 0
                for step in range(min(h,len(close)-t)):
                    k = t+step
                    if not np.isfinite(hi[k]+lo[k]) or not hi[k]>=lo[k]>0:
                        break
                    if hi[k]>=upper or lo[k]<=lower:
                        if step==0 and (t<join or not (ph[t-join]>=upper or pl[t-join]<=lower)):
                            break
                        direct = step+1
                        break
                    direct = -(step+1)
                assert direct==codes[t,coin,j],(t,coin,h,direct,codes[t,coin,j])
                count+=1
    results = json.loads((EVIDENCE/"results.json").read_text())
    assert ar.digest(WORK/"alerts.parquet")==results["ledger"]
    assert ar.digest(WORK/"historical-probabilities.npy")==results["forecasts"]
    tape = np.load(WORK/"historical-probabilities.npy",mmap_mode="r")
    offsets = [(ar.ix(ar.JUNE)+60,0),(ar.ix(ar.PIVOT)+1440,1),(len(widths)-80,2)]
    checked = 0
    for t,j in offsets:
        time = pd.Timestamp(ar.START+t*ar.MIN,unit="ms",tz="UTC")
        pp = forecast(time,ar.COINS[j],"historical")
        for k,r in enumerate(pp["estimates"]):
            value = tape[t-ar.ix(ar.DEV),j,k,0]
            if r["eligible"]:
                np.testing.assert_allclose(r["timely_either_probability"],value,atol=2e-5,rtol=1e-3)
                checked += 1
            else:
                assert np.isnan(value)
    assert checked>0
    ledger = pd.read_parquet(WORK/"alerts.parquet")
    assert not ledger.duplicated(["coin","horizon","arm","origin"]).any()
    remaining = (np.where(ledger.period=="early",ar.PIVOT,ar.END)-ledger.origin)//ar.MIN
    assert (ledger.touch_code.abs()<=remaining).all()
    known = (ledger.touch_code>0) | (ledger.touch_code==-ledger.horizon)
    np.testing.assert_array_equal(np.where(known,ledger.touch_code>=3,-1), ledger.grade)
    for stage in ("historical","final"):
        meta = json.loads((EVIDENCE/(stage+".json")).read_text())
        cov = pd.read_csv(EVIDENCE/"coverage.csv")
        prefix = cov[cov.period==("fit" if stage=="historical" else "all_fit")]
        assert all(e["train_pairs"]==prefix.known.sum() for e in meta["epochs"])
        assert ar.digest(EVIDENCE/(stage+".pt"))==meta["checkpoint"]
    ar.savej(EVIDENCE/"verification.json",dict(independent_path_checks=count,checkpoint_probabilities=checked,
             unique_alert_keys=len(ledger),partition_counts_reconciled=True,artifact_hashes_verified=True))
    print("Independent path checks:",count,"; reproduced forecast probabilities:",checked)


if __name__=="__main__":
    verify()
