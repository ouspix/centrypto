"""Stack archived older forecast values with explicit as-of delay and age controls."""
import hashlib
import json
import time

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from ranking import log_odds
from warning_data import FORECAST_KEYS, FULL_PRICE, KEY, MIN, OUT, STAGES, frame, one, write_scores

PERIOD = 5 * MIN
RT = one.RT


def load_old():
    base = RT / "binance-parity-followup/april-gate-forecasts.parquet"
    risk_file = RT / "dsp-desk-validation/multiscale-opportunities.parquet"
    precursors = RT / "movement-detection"
    stored = {base, risk_file}
    april = pd.read_parquet(base, columns=["seed", *KEY, "tree"])
    april = april.loc[april.seed.eq(17), KEY + ["tree"]].rename(columns={"tree": "legacy_rv"})
    outer = pd.read_parquet(risk_file, columns=KEY + ["reference_1"]).rename(
        columns={"reference_1": "legacy_rv"})
    # The archived table evaluates outer months starting in May. April comes
    # from the saved out-of-fit p80 gate of the same frozen reference tree.
    assert not april.duplicated(KEY).any() and not outer.duplicated(KEY).any()
    assert april.origin.max() < outer.origin.min()
    splits = RT / "five-minute-14/indices.npz"
    stored.add(splits)
    idx = np.load(splits)
    panel, *_ = one.panel_and_labels()
    out = {}
    for stage in ("tune", *STAGES):
        timing_file = precursors / f"forecasts-{stage}.parquet"
        size_file = RT / "zip-extension/predictions/stack-filtered-gru" / (stage + ".npz")
        stored.update((timing_file, size_file))
        timing = pd.read_parquet(timing_file, columns=KEY + ["timing"]).rename(
            columns={"timing": "legacy_timing"})
        rows = idx[stage]
        with np.load(size_file) as artifact:
            q = artifact["risk"][:, :, 1]
        assert q.shape == (len(rows), 14)
        origins = panel["origin"][rows]
        aa, jj = np.where(panel["active"][rows] & np.isfinite(q))
        vol = pd.DataFrame(dict(origin=origins[aa], asset=jj, legacy_size=q[aa, jj]))
        assert np.isin(timing.origin, origins).all()
        vol = timing.merge(vol, how="outer", on=KEY, validate="one_to_one")
        risk = april if stage == "tune" else outer
        # The stage boundaries come from the original split index and must
        # prevent another partition's previous-hour forecasts leaking in.
        risk = risk.loc[risk.origin.between(origins.min(), origins.max())]
        out[stage] = vol.merge(risk, how="outer", on=KEY, validate="one_to_one")

    root = OUT.parents[2]
    receipts = {}
    for path in sorted(stored):
        with path.open("rb") as stream:
            receipts[str(path.relative_to(root))] = {
                "bytes": path.stat().st_size, "sha256": hashlib.file_digest(stream, "sha256").hexdigest()}
    manifests = (
        "dsp-binance-parity/FOLLOWUP_ARTIFACTS.json",
        "dsp-desk-validation/ARTIFACTS.json",
        "dsp-desk-validation/INPUTS.json",
        "dsp-movement-detection/ARTIFACTS.json",
        "dsp-proposal-review/ARTIFACTS.json",
    )
    expected = {}
    for location in manifests:
        doc = json.loads((root / "reports" / location).read_text())
        for key, row in doc.get("members", doc.get("files", {})).items():
            if key in receipts:
                assert receipts[key]["sha256"] == row["sha256"], key
                expected[key] = location
    size_manifest = RT / "zip-extension/manifest.json"
    size_source = json.loads(size_manifest.read_text())["files"]
    for key in receipts:
        if "/stack-filtered-gru/" in key:
            assert receipts[key]["sha256"] == size_source[key], key
            expected[key] = str(size_manifest.relative_to(root))
    assert set(receipts) == set(expected)
    for key, origin in expected.items():
        receipts[key]["prior_manifest"] = origin
    (OUT / "legacy-inputs.json").write_text(json.dumps(receipts, indent=2) + "\n")
    return out


def attach_old(frame, history, delay):
    values = history.set_index(KEY, verify_integrity=True)[list(FORECAST_KEYS)]
    t = frame.origin.to_numpy()
    a = frame.asset.to_numpy()
    prior = ((t - delay * MIN) // PERIOD) * PERIOD
    output = pd.DataFrame(index=frame.index)
    for k in FORECAST_KEYS:
        x = values[k].reindex(pd.MultiIndex.from_arrays([prior, a])).to_numpy()
        left = values[k].reindex(pd.MultiIndex.from_arrays([prior - PERIOD, a])).to_numpy()
        age = t - prior - delay * MIN
        use = ~np.isfinite(x) & (age == 0) & np.isfinite(left)
        x[use] = left[use]
        age[use] += PERIOD
        output[k] = x
        output[f"age_{k}"] = np.where(np.isfinite(x), age / MIN, -1.0)
        known = np.isfinite(x)
        assert np.all((age[known] >= 0) & (age[known] <= PERIOD))
    return output


def main():
    old = load_old()
    tune, outer = frame("tune"), frame("outer")
    y = tune.target.to_numpy()
    known = y >= 0
    base_scores = [log_odds(pd.read_parquet(OUT / p)[FULL_PRICE])
                   for p in ("tune-scaling.parquet", "scores-scaling.parquet")]
    scores, receipts, support = {}, [], []
    for delay in (1, 2):
        archived_dev = attach_old(tune, old["tune"], delay)
        archived_test = pd.concat([attach_old(outer[outer.stage.eq(s)], old[s], delay) for s in STAGES])
        assert archived_test.index.equals(outer.index)
        for tag, f in (("tune", archived_dev), *[(s, archived_test.loc[outer.stage.eq(s)]) for s in STAGES]):
            support.append(dict(delay_minutes=delay, stage=tag, rows=len(f),
                                **{k: int(f[k].notna().sum()) for k in FORECAST_KEYS}))
        dev, test = archived_dev[list(FORECAST_KEYS)].to_numpy(), archived_test[list(FORECAST_KEYS)].to_numpy()
        center = np.nanmean(dev[known], axis=0)
        scale = np.maximum(1e-4, np.nanstd(dev[known], axis=0))
        transformed = [np.nan_to_num(np.clip((a - center) / scale, -10, 10)) for a in (dev, test)]
        common = []
        for f, legacy, score in zip((tune, outer), (archived_dev, archived_test), base_scores):
            ages = legacy[[f"age_{k}" for k in FORECAST_KEYS]].to_numpy()
            common.append(np.column_stack((score, np.log1p(f.width_bp), np.eye(5)[f.offset.to_numpy()],
                                           ages, ages >= 0)))
        arms = {"stack_control": [], **{k: [j] for j, k in enumerate(FORECAST_KEYS)}, "legacy_all": [0, 1, 2]}
        for name, columns in arms.items():
            begin = time.monotonic()
            fit, eval_x = [np.column_stack((b, v[:, columns])) for b, v in zip(common, transformed)]
            m = LogisticRegression(C=0.1, max_iter=500).fit(fit[known], y[known])
            arm = f"{name}_delay{delay}"
            scores[arm] = m.decision_function(eval_x)
            receipts.append(dict(arm=arm, fit_rows=int(known.sum()), positives=int(y[known].sum()),
                                 seconds=time.monotonic() - begin))
    pd.DataFrame(support).to_csv(OUT / "legacy-support.csv", index=False)
    write_scores("legacy", scores, receipts)


if __name__ == "__main__":
    main()
