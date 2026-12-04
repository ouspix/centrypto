"""Reproduce the two April-only supervised fits and test the original gate."""
import joblib
import numpy as np
import pandas as pd
import torch

from followup_labels import OUT, PREV, SCENARIOS, RT
from common import MIN, DAY, months, pq
from cheap import setup, flat_design, CORE, pin
from representation import normalize, fit, predict, NUM, N


def main():
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    p, o, ids, d, yy, clock = setup()
    _, cut, dev_end, _ = next(months())
    x, _, _ = normalize(p["values"][:, :, NUM], p["observed"][:, :, NUM], np.searchsorted(p["origin"], cut))
    shape = p["active"].shape
    y = yy[:, 5].reshape(shape).copy()
    clock = clock[:, 5].reshape(shape)
    vol = p["vol"].astype(np.float32)
    eligible = p["active"] & (np.arange(len(vol))[:, None] >= N-1)
    end = p["origin"][:, None] + 61*MIN
    train = eligible & np.isfinite(y) & (clock > 0) & (clock < cut) & (end < cut)
    dev = np.flatnonzero((p["origin"] >= cut) & (p["origin"] < dev_end))
    part = np.flatnonzero((o >= cut) & (o < dev_end))
    tree = joblib.load(PREV / "ladder/2026-05-rv60.joblib")[3]
    feats = flat_design(d, part, ids, vol.ravel(), CORE, CORE)
    orig = np.load(OUT / "april-labels.npz")
    np.testing.assert_array_equal(orig["origin"], p["origin"][dev])
    np.testing.assert_array_equal(orig["original_label"], y[dev])
    np.testing.assert_array_equal(orig["original_ready"], clock[dev])
    rp = np.sort(np.array([m.predict(feats) for m in tree]), axis=0)[1].reshape(y[dev].shape) * vol[dev] * np.sqrt(61/5)
    timestamp = np.broadcast_to(p["origin"][dev, None], rp.shape)
    previous = pd.read_csv(RT / "program-closeout/ssl-gate.csv").set_index("seed")
    rows = []
    predictions = []
    for seed in (17,71):
        model, _ = fit("raw",32,seed,x,p["observed"][:,:,NUM],p["active"],vol,y,train,"April_ssl_gate")
        pred = predict(model,x,p["observed"][:,:,NUM],dev,p["active"],vol)
        predictions.append(pd.DataFrame(dict(seed=seed, origin=timestamp.ravel(), asset=np.tile(np.arange(rp.shape[1]), len(dev)),
                                             tree=rp.ravel(), gru=pred.ravel())))
        for tag in SCENARIOS:
            y0, t = orig[tag + "_label"], orig[tag + "_ready"]
            use = eligible[dev] & (end[dev] < dev_end) & np.isfinite(y0) & (t > 0) & (t < dev_end)
            cost = pin(y0,rp,.8)-pin(y0,pred,.8)
            gain = pd.Series(cost[use]).groupby(timestamp[use]//DAY).mean().mean()
            if tag == "original":
                assert use.sum() == previous.loc[seed, "n"]
                np.testing.assert_allclose(gain,previous.loc[seed,"gain_vs_frozen_tree"],rtol=0,atol=2e-6)
            rows.append(dict(scenario=tag, seed=seed, n=use.sum(), gain_vs_frozen_tree=gain, required=.05, passed=gain>.05))
    pd.DataFrame(rows).to_csv(OUT / "april-gate.csv", index=False)
    pq(pd.concat(predictions), OUT / "april-gate-forecasts.parquet")
    print(pd.DataFrame(rows).to_string(index=False), flush=True)


if __name__ == "__main__":
    main()
