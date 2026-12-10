"""Join the two native price/feature vintages and label the unbroken time axis."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import paths as original
from paths import COINS, MIN, RT, ROOT, digest, savej, paths, fixtures
from settings import MAY, DEV, JUNE, END

DENSE = RT / "action-values/all-minutes"
LATER = RT / "per-coin-return"
OUT = RT / "three-percent-full-history"
EVID = HERE / "evidence"
PIVOT = original.PIVOT
START = int(np.load(DENSE / "origin.npy", mmap_mode="r")[0])


def ix(ms):
    return (ms - START) // MIN


def read(name, folder=OUT):
    return np.load(folder / f"{name}.npy", mmap_mode="r")


def truncate(duration, event, a, b):
    left = np.arange(b-a, 0, -1, dtype=np.int32)[:, None]
    return np.minimum(duration[a:b], left), np.where(duration[a:b] <= left, event[a:b], 0)


def prepare():
    EVID.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)
    fixtures()
    sealed = json.loads((original.EVID / "inputs.json").read_text())
    sealed[str((DENSE / "x.npy").relative_to(ROOT))] = json.loads(
        (HERE.parents[1] / "dsp-per-coin-return/evidence/feature-provenance.json").read_text()
    )["may_source_sha256"]
    sources = [DENSE / f"{k}.npy" for k in ("origin", "x", "eligible", "native-high",
                                              "native-low", "native-close", "native-available_at")]
    sources += [ROOT / k for k in sealed]
    inputs = {str(f.relative_to(ROOT)): digest(f) for f in sorted(set(sources))}
    assert all(inputs[k] == v for k, v in sealed.items())
    t = read("origin", DENSE)
    np.testing.assert_array_equal(t, START + np.arange(len(t)) * MIN)
    join = ix(MAY)
    n = ix(END)
    assert join > 0 and n - join == len(read("eligible", LATER))
    for key, old in (("x", "inputs"), ("eligible", "eligible")):
        x = read(key, DENSE)
        later = read(old, LATER)
        # The May overlap was produced from exactly the same encoded inputs.
        for i in range(0, ix(JUNE) - join, 4096):
            j = min(i+4096, ix(JUNE) - join)
            np.testing.assert_array_equal(x[join+i:join+j], later[i:j])
        dest = np.lib.format.open_memmap(OUT / f"{key}.npy", mode="w+", dtype=x.dtype,
                                         shape=(n, *x.shape[1:]))
        dest[:join] = x[:join]
        dest[join:] = later
        dest.flush()
    ready = read("native-available_at", DENSE)[:join]
    timely = (ready > 0) & (ready <= t[:join, None] + MIN + 1000)
    def price(key):
        prefix = np.where(timely, read("native-"+key, DENSE)[:join], np.nan)
        return np.concatenate([prefix, read(key, LATER)])
    high, low, close = [price(k) for k in ("high", "low", "close")]
    anchor = np.roll(close, 1, axis=0)
    anchor[0] = np.nan
    active = read("eligible") & np.isfinite(anchor) & (anchor > 0)
    recent = np.log(pd.DataFrame(close)).diff().abs().rolling(60, min_periods=45).mean().shift(1)
    duration = np.empty(active.shape, np.int32)
    event = np.empty(active.shape, np.int8)
    # The validated post-two-second mark tape starts May 1. Earlier first-bar
    # touches cannot contribute a positive outcome without print confirmation.
    for j in range(len(COINS)):
        def extrema(key):
            return np.r_[np.full(join, np.nan), read(key, LATER)[:, j]]
        duration[:, j], event[:, j], _ = paths(anchor[:, j], high[:, j], low[:, j],
                                               extrema("posthigh"), extrema("postlow"))
    np.save(OUT / "duration.npy", duration)
    np.save(OUT / "event.npy", event)
    np.save(OUT / "active.npy", active)
    np.save(OUT / "recent.npy", recent.to_numpy())
    old = np.load(original.WORK / "labels.npz")
    for name in ("early", "late"):
        a, b = original.PART[name]
        d, e = truncate(duration, event, a+join, b+join)
        np.testing.assert_array_equal(d, old["duration"][a:b])
        np.testing.assert_array_equal(e, old["event"][a:b])
        np.testing.assert_array_equal(active[a+join:b+join], old["active"][a:b])
    rows = []
    for stage, a, b in [("selection_fit", 0, ix(DEV)), ("development", ix(DEV), ix(JUNE)),
                        ("early", ix(JUNE), ix(PIVOT)), ("late", ix(PIVOT), n), ("final_fit", 0, n)]:
        d, e = truncate(duration, event, a, b)
        for j, coin in enumerate(COINS):
            k = active[a:b, j]
            row = dict(stage=stage, coin=coin, eligible=int(k.sum()), open_fit=int((k & (d[:,j]>0)).sum()),
                       up=int((k & (e[:,j]==1)).sum()), down=int((k & (e[:,j]==2)).sum()),
                       both=int((k & (e[:,j]==3)).sum()))
            row["short_pairs"] = sum(int((k & ((e[:,j]>0) | (d[:,j]>=h))).sum()) for h in (5,10,15,30))
            rows.append(row)
    pd.DataFrame(rows).to_csv(EVID / "coverage.csv", index=False)
    manifest = dict(start=START, cutoff=END, inputs=inputs,
          derived={k: digest(OUT / f"{k}.npy") for k in ("x","eligible","active","duration","event","recent")})
    sealed_file = EVID / "sources.json"
    if sealed_file.exists():
        assert manifest == json.loads(sealed_file.read_text()), "Archive differs from sealed run"
    else:
        savej(sealed_file, manifest)
    print("Both outer label and eligibility tapes reproduced exactly.", flush=True)


if __name__ == "__main__":
    prepare()
