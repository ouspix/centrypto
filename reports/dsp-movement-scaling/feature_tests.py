"""Volume and energy attribution, separate barrier windows and lagged peer control."""
import numpy as np
import pandas as pd

from warning_data import MIN, OUT, capacity, frame, matrix, one, tree, write_scores
from data import NATIVE
from common import checked_patch


def volume_ratio(values):
    """Compare the latest bar to the preceding hour of admitted minute volumes."""
    valid = np.isfinite(values)
    cs = np.cumsum(np.where(valid, values, 0), axis=0, dtype="float64")
    cn = np.cumsum(valid, axis=0, dtype="int32")
    cs[60:] -= cs[:-60].copy()
    cn[60:] -= cn[:-60].copy()
    out = np.full(values.shape, np.nan, dtype="float32")
    mean = cs[59:-1] / np.maximum(cn[59:-1], 1)
    ratio = np.log1p(values[60:]) - np.log1p(mean)
    out[60:] = np.where(cn[59:-1] >= 48, ratio, np.nan)
    return out


def volume_source():
    panel, *_ = one.panel_and_labels()
    start, minutes, _ = capacity.replay.tape(panel)
    cols = ["instrument_id", "timestamp", "open", "high", "low", "close", "volume"]
    native = pd.read_parquet(NATIVE, columns=cols, filters=[
        ("instrument_id", "in", panel["coins"]), ("timestamp", ">=", start)])
    patch = pd.read_parquet(checked_patch(), columns=cols)
    vol = np.full(minutes["close"].shape, np.nan, dtype="float32")
    for group in (native, patch):
        r = (group.timestamp.to_numpy() - start) // MIN
        a = pd.Categorical(group.instrument_id, categories=panel["coins"]).codes
        use = (r >= 0) & (r < len(vol)) & (a >= 0)
        r, a = r[use], a[use]
        group = group.loc[use]
        receipt = minutes["available_at"][r, a]
        matched = (receipt > 0) & (receipt <= start + (r + 1) * MIN + 1000)
        for k in ("open", "high", "low", "close"):
            matched &= group[k].to_numpy() == minutes[k][r, a]
        v = group.volume.to_numpy()
        matched &= np.isfinite(v) & (v >= 0)
        r, a, v = r[matched], a[matched], v[matched]
        prior = vol[r, a]
        assert np.all(np.isnan(prior) | (prior == v.astype("float32")))
        vol[r, a] = v
    return start, volume_ratio(vol)


def leave_one_out(frame, latest):
    pivot = np.full((frame.origin.nunique(), 14), np.nan, dtype="float32")
    group = pd.factorize(frame.origin, sort=False)[0]
    asset = frame.asset.to_numpy(dtype=int)
    pivot[group, asset] = latest
    context = np.full_like(pivot, np.nan)
    from warnings import catch_warnings, filterwarnings
    with catch_warnings():
        filterwarnings("ignore", message="All-NaN slice encountered")
        for a in range(14):
            peers = pivot[:, np.arange(14) != a]
            context[:, a] = np.where(
                np.isfinite(peers).sum(axis=1) >= 2, np.nanmedian(peers, axis=1), np.nan)
    return context[group, asset]


def main():
    train, outer = frame("train"), frame("outer")
    y = train.target.to_numpy()
    keys = np.flatnonzero(y >= 0)
    base_x, base_z = [matrix(p, "price") for p in ("train", "outer")]
    start, volume = volume_source()
    values = [volume[(p.origin.to_numpy() - start) // MIN - 1, p.asset.to_numpy(dtype=int)]
              for p in (train, outer)]
    avail = [np.isfinite(v).astype("float32") for v in values]
    print("Volume coverage", [int(b.sum()) for b in avail], flush=True)
    context = [leave_one_out(p, x[:, 8]) for p, x in ((train, base_x), (outer, base_z))]
    scores, receipts = {}, []

    def fit(name, x, z, target=y):
        output, info = tree(x, target, keys, [z])
        scores[name] = output[0]
        receipts.append(dict(arm=name, **info))
        print(name, info, flush=True)

    def augmented(name, columns):
        a, b = columns
        fit(name, np.column_stack((base_x, a)), np.column_stack((base_z, b)))

    augmented("volume_flag", avail)
    augmented("volume", [np.column_stack((a, v)) for a, v in zip(avail, values)])
    energy = [matrix(p, "energy") for p in ("train", "outer")]
    augmented("energy_flags", [z[:, base_x.shape[1]:base_x.shape[1] + 3] for z in energy])
    fit("energy_values", *energy)
    augmented("peer", context)

    for bucket, name in enumerate(("current_window", "next_window")):
        target = ((y == 1) & train.target_bucket.eq(bucket).to_numpy()).astype("int8")
        fit(name, base_x, base_z, target)
    np.testing.assert_array_equal(
        ((train.target_bucket.ge(0)) & train.proved)[y >= 0].to_numpy(), y[y >= 0].astype(bool))
    p = scores.pop("current_window")
    q = scores.pop("next_window")
    scores["window_sum_raw"] = p + q
    off = outer.offset.to_numpy()
    scores["window_sum"] = np.where(off <= 3, p, 0) + np.where(off >= 1, q, 0)
    pd.DataFrame([dict(partition=name, rows=len(g), volume_supported=int(a.sum()),
                      peers_supported=int(np.isfinite(c).sum()))
                  for name, g, a, c in zip(("train", "outer"), (train, outer), avail, context)]
                 ).to_csv(OUT / "feature-support.csv", index=False)
    write_scores("features", scores, receipts)


if __name__ == "__main__":
    main()
