"""Reproduce the published scores and historical warning decisions, offline."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RT = ROOT / ".runtime/dsp-v3"
ZIP = RT / "zip-extension"
OUT = RT / "movement-detection"
DESK = HERE.parent / "dsp-desk-validation"
OLD = RT / "dsp-desk-validation"
KEY = ["origin", "asset"]
STAGES = ("confirmation", "reserve")
ARMS = ("recent", "incumbent", "timing")
MIN = 60000
DAY = 1440 * MIN
CUTOFF = int(pd.Timestamp("2026-12-01T07:40:00Z").timestamp() * 1000)
sys.path.insert(0, str(DESK))
import capacity


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def verify_inputs():
    registrations = {}
    for folder in ("dsp-desk-validation", "dsp-native-audit", "dsp-binance-parity",
                   "dsp-program-closeout", "dsp-offline-2026-12-02"):
        for name in ("INPUTS.json", "ARTIFACTS.json", "FOLLOWUP_ARTIFACTS.json"):
            file = HERE.parent / folder / name
            if file.is_file():
                info = json.loads(file.read_text())
                for key, row in info.get("files", info.get("members", {})).items():
                    if isinstance(row, dict) and "sha256" in row:
                        if key in registrations and registrations[key][0]["sha256"] != row["sha256"]:
                            raise ValueError(f"Conflicting inherited receipts: {key}")
                        registrations[key] = row, str(file.relative_to(ROOT))
    requested = [
        "continuation-20261202/execution/minutes.parquet",
        "offline-20261202/economics/minute-corrections.parquet",
        "november-gap/boundary/dataset/bars.parquet",
        "november-gap/minute-checks.parquet", "november-gap/raw/recorder-minutes.parquet",
        "november-gap/raw/vps-minutes.parquet",
        "five-minute-14/indices.npz", "five-minute-14/splits.json",
        "zip-extension/vol.npy", "zip-extension/tabular.npy", "zip-extension/path-risk/outcomes.npz",
        "zip-extension/path-risk/scores.csv",
        "binance-parity-followup/five-intrabar-predictions.parquet",
        "dsp-native-audit/risk-alert-opportunities.parquet",
        "dsp-desk-validation/alert-april-scores.parquet",
        "dsp-desk-validation/alert-native-adjudication.parquet",
        "dsp-desk-validation/alert-fixed-decisions.parquet",
    ]
    requested += [f"zip-extension/panel/{k}" for k in (
        "times.npy", "active.npy", "values.npy", "observed.npy", "ages.npy", "panel.json")]
    requested += [f"zip-extension/predictions/current/{s}.npz" for s in ("tune", *STAGES)]
    requested += [str(p.relative_to(RT)) for p in sorted((RT / "november-gap/raw").glob("5m-*.json"))]
    frozen = json.loads((HERE / "ADDITIONAL_INPUTS.json").read_text())
    checked = {}
    for name in requested:
        file = RT / name
        key = str(file.relative_to(ROOT))
        row, provenance = registrations.get(key, (frozen.get(name), "ADDITIONAL_INPUTS.json"))
        if row is None:
            raise ValueError(f"No recorded digest for {name}")
        observed = digest(file)
        if observed != row["sha256"] or file.stat().st_size != row["bytes"]:
            raise ValueError(f"{name} disagrees with {provenance}")
        checked[key] = dict(**row, prior_manifest=provenance)
    (OUT / "input-verification.json").write_text(json.dumps(checked, indent=2) + "\n")
    print(f"Verified {len(checked)} input members", flush=True)


def fit_classifier(features, labels):
    model = HistGradientBoostingClassifier(
        max_iter=40, max_leaf_nodes=15, min_samples_leaf=100,
        early_stopping=False, random_state=7).fit(features, labels)
    np.testing.assert_array_equal(model.classes_, np.arange(1, 7))
    return model


def panel_and_labels():
    p = capacity.load_panel()
    splits = np.load(RT / "five-minute-14/indices.npz")
    labels = np.load(ZIP / "path-risk/outcomes.npz")
    ready = labels["receipts"][..., 1]
    y = labels["barrier"]
    known = {}
    for stage in ("train", "tune", *STAGES):
        ix = splits[stage]
        end = capacity.CUT[stage]["end_ms"]
        known[stage] = p["active"][ix] & (y[ix] > 0) & (ready[ix] > 0) & (ready[ix] < end)
    return p, splits, y, known


def index_frame(p, ix, use, stage):
    r, a = np.where(use)
    return pd.DataFrame(dict(row=ix[r], origin=p["origin"][ix[r]], asset=a, stage=stage))


def reproduce():
    p, splits, y, known = panel_and_labels()
    data = np.load(ZIP / "tabular.npy", mmap_mode="r")
    vol = np.load(ZIP / "vol.npy", mmap_mode="r")
    ix = splits["train"]
    model = fit_classifier(data[ix][known["train"]].astype("float32"), y[ix][known["train"]])
    width = {}
    for stage in ("tune", *STAGES):
        with np.load(ZIP / "predictions/current" / (stage+".npz")) as f:
            width[stage] = f["risk"][..., 0]
    ix = splits["tune"]
    dev = known["tune"]
    calibrators = [capacity.calibrate(z[dev], y[ix][dev]) for z in (vol[ix], width["tune"]/vol[ix])]
    original_cdf = pd.read_parquet(RT/"binance-parity-followup/five-intrabar-predictions.parquet",
                                   filters=[("target","=","time-to-one-vol-barrier")])
    original_scores = pd.read_csv(ZIP/"path-risk/scores.csv").query(
        "target=='time-to-one-vol-barrier'").set_index("stage")
    prior = pd.read_parquet(RT/"dsp-native-audit/risk-alert-opportunities.parquet")
    frames, brier = {}, []
    for stage in ("tune", *STAGES):
        ix = splits[stage]
        active = p["active"][ix]
        f = index_frame(p, ix, active, stage)
        x = data[ix][active].astype("float32")
        cdfs = [prob[np.searchsorted(edge, s[active])] for
                (edge, prob), s in zip(calibrators, (vol[ix], width[stage]/vol[ix]))]
        cdfs.append(model.predict_proba(x).cumsum(axis=1)[:, :5])
        f["hit_minute"] = np.where(known[stage][active], y[ix][active], -1)
        for arm, q in zip(ARMS, cdfs):
            f[arm] = q[:, 4] - q[:, 0]
            for j in range(5):
                f[f"{arm}_cdf{j+1}"] = q[:,j]
        frames[stage] = f
        if stage == "tune":
            old = pd.read_parquet(OLD/"alert-april-scores.parquet")
            pd.testing.assert_frame_equal(f[old.columns], old, check_dtype=False, atol=1e-12, rtol=0)
            continue
        old = prior[prior.stage.eq(stage)]
        check = f[old[KEY].columns.tolist()+["incumbent","timing"]].merge(
            old[KEY+["incumbent","timing"]],on=KEY,validate="one_to_one")
        assert len(check) == len(old) == len(f)
        for arm in ("incumbent", "timing"):
            np.testing.assert_allclose(check[arm+"_x"],check[arm+"_y"],rtol=0,atol=1e-12)
        saved = original_cdf[original_cdf.stage.eq(stage)].merge(f, on=KEY, validate="one_to_one")
        for arm, archived in zip(ARMS, ("vol","current","specialized")):
            cols = [f"{arm}_cdf{j+1}" for j in range(5)]
            np.testing.assert_allclose(saved[cols],saved[[archived+str(j) for j in range(5)]],
                                       atol=1e-7,rtol=0)
            k = f.hit_minute.gt(0)
            loss = ((f.loc[k,"hit_minute"].to_numpy()[:,None] <= np.arange(1,6))-f.loc[k,cols])**2
            score = loss.mean(axis=1).groupby((f.loc[k,"origin"]//DAY)).mean().mean()
            expected = original_scores.loc[stage]
            assert k.sum() == expected.n
            np.testing.assert_allclose(score,expected[archived],rtol=0,atol=5e-7)
            brier.append(dict(stage=stage,arm=arm,n=int(k.sum()),brier=score,published=expected[archived]))
    pd.DataFrame(brier).to_csv(OUT/"benchmark-brier.csv",index=False)

    # Refit the published April one-per-origin thresholds and replay its archived labels.
    capacity.OUT = OUT
    outer = pd.concat([frames[k] for k in STAGES], ignore_index=True)
    old = pd.read_parquet(OLD/"alert-fixed-decisions.parquet")
    fixed = capacity.budget(frames["tune"],outer).merge(
        old[KEY+["incumbent_capacity","timing_capacity"]],on=KEY,validate="one_to_one",suffixes=("","_old"))
    for arm in ("incumbent","timing"):
        k = arm+"_capacity"
        np.testing.assert_array_equal(fixed[k],fixed[k+"_old"])
    z = pd.read_parquet(OLD/"alert-native-adjudication.parquet")
    published = pd.read_csv(DESK/"evidence/alert-capacity-results.csv").query(
        "mode=='capacity' and scope=='all' and asset=='all'")
    results = []
    for delay in (0,1):
        judged = capacity.adjudicate(z,delay)
        for arm in ("incumbent","timing"):
            v = judged[judged[arm+"_capacity"]]
            expected = published[published.arm.eq(arm)&published.delay.eq(delay)].iloc[0]
            fields = dict(issued=len(v), catches=int(v.catch_low.sum()), possible_catches=int(v.catch_high.sum()),
                          zero_touch=int(v.definite_no_hit.sum()), late=int(v.definite_late.sum()))
            for k,val in fields.items():
                assert val == expected[k], (arm,delay,k,val,expected[k])
            results.append(dict(arm=arm,delay_minutes=delay,**fields))
    pd.DataFrame(results).to_csv(OUT/"benchmark-causal-alerts.csv",index=False)
    print("Reproduced original Brier scores and original causal alert counts", flush=True)
    return frames


def verified_trades():
    """Frozen market event evidence. Retrieval dates do not timestamp availability."""
    raw = RT/"offline-20261202/economics/raw"
    ledger = pd.read_csv(DESK/"evidence/alert-trade-sources.csv")
    tapes = {}
    for origin, rows in ledger[ledger.admissible].groupby("origin"):
        path = raw/f"sqd-{origin}.ndjson.gz"
        assert rows.source_sha256.nunique() == 1 and digest(path) == rows.source_sha256.iloc[0]
        events = {s:[] for s in rows.coin}
        with gzip.open(path,"rt") as file:
            for line in file:
                block = json.loads(line)
                t = int(block["header"]["timestamp"])
                if origin <= t < origin+5*MIN:
                    for tick in block.get("fills",()):
                        if tick["crossed"] and tick["coin"] in events:
                            assert t == int(tick["time"])
                            events[tick["coin"]].append((t,float(tick["px"]),tick["tid"]))
        for r in rows.itertuples():
            tape = events[r.coin]
            assert len(tape) == r.events and len({t[2] for t in tape}) == len(tape)
            tapes[(int(origin),int(r.asset))] = (
                np.asarray([t[0] for t in tape],dtype="int64"),np.asarray([t[1] for t in tape]))
    return tapes


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True,parents=True)
    verify_inputs()
    for stage,frame in reproduce().items():
        frame.to_parquet(OUT/f"forecasts-{stage}.parquet",index=False,compression="zstd")
