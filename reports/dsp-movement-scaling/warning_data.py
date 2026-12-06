"""Frozen historical data and shared fit and scoring helpers."""
import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "dsp-movement-precursors"))
from study_common import DAY, MIN, OUT as PRIOR, STAGES, KEY, audit, capacity, one
from pattern_features import anchor_metadata, batches, feature_matrices
from pattern_score import schedule
from catalog import episodes, make_stage

OUT = one.RT / "movement-scaling"
EVIDENCE = HERE / "evidence"
FULL_PRICE = "price_all_small"
FORECAST_KEYS = ("legacy_timing", "legacy_rv", "legacy_size")


def verify_inputs():
    root = HERE.parents[1]
    previous = HERE.parent / "dsp-movement-precursors"
    expected = json.loads((previous / "evidence/input-verification.json").read_text())
    manifest = json.loads((previous / "ARTIFACTS.json").read_text())["members"]
    files = [PRIOR / f"predictions-{stage}.parquet" for stage in ("tune", *STAGES)]
    expected.update({str(f.relative_to(root)): manifest[str(f.relative_to(root))] for f in files})
    for name, row in expected.items():
        path = root / name
        assert path.stat().st_size == row["bytes"], name
        with path.open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == row["sha256"], name
    return expected


def all_features(frame, meta, start, minutes, native):
    parts = [feature_matrices(batch, meta, start, minutes, native)[0] for batch in batches(frame)]
    return [np.concatenate(arm) for arm in zip(*parts)]


def setup():
    panel, splits, y, known = one.panel_and_labels()
    source = capacity.replay.tape(panel)
    start, minutes, _ = source
    native = one.native_features(start, minutes)
    raw, _, _ = make_stage(panel, splits, y, known, source, {}, "train", np.full(14, np.inf))
    train_ref, _ = episodes(raw)
    train, _ = one.opportunity(start, panel, splits, train_ref, native, "train")
    audited = pd.concat([audit(batch, train_ref, panel, "train") for batch in batches(train)])
    assert train.index.equals(audited.index)
    train = train[KEY + ["offset"]].join(audited)
    designs = all_features(train, anchor_metadata(train_ref), start, minutes, native)
    from study_common import reference
    meta = anchor_metadata(reference())
    outer_frames = [pd.read_parquet(PRIOR / f"predictions-{s}.parquet") for s in STAGES]
    dates = pd.concat(outer_frames).assign(day=lambda f: f.origin // DAY)[["stage", "day"]]
    dates = dates.drop_duplicates().set_index("day").sort_index()
    clocks = schedule(dates.index)
    outer = pd.concat([p[p.origin.isin(clocks)] for p in outer_frames], ignore_index=True)
    tune = pd.read_parquet(PRIOR / "predictions-tune.parquet")
    assert outer.origin.nunique() == 5098
    for name, frame, matrices in (
        ("train", train, designs),
        ("tune", tune, all_features(tune, meta, start, minutes, native)),
        ("outer", outer, all_features(outer, meta, start, minutes, native)),
    ):
        frame.to_parquet(OUT / f"{name}.parquet", index=False)
        for k, view in zip(("distance", "price", "energy"), matrices):
            np.save(OUT / f"{name}-{k}.npy", view)
    dates.to_csv(OUT / "dates.csv")
    print(f"Prepared {len(train):,} training rows and {len(outer):,} common-clock evaluations", flush=True)


def frame(tag):
    return pd.read_parquet(OUT / f"{tag}.parquet")


def matrix(tag, name):
    return np.load(OUT / f"{tag}-{name}.npy", mmap_mode="r")


def tree(x, y, rows, test, turns=40, leaves=15):
    begin = time.monotonic()
    model = HistGradientBoostingClassifier(
        max_iter=turns, max_leaf_nodes=leaves, min_samples_leaf=100,
        early_stopping=False, random_state=7,
    ).fit(x[rows], y[rows])
    charts = [model.predict_proba(z)[:, 1] for z in test]
    return charts, {"fit_rows": len(rows), "positives": int(y[rows].sum()),
                    "iterations": turns, "leaves": leaves, "seconds": time.monotonic() - begin}


def write_scores(name, scores, receipts, tune=None):
    pd.DataFrame(scores).to_parquet(OUT / f"scores-{name}.parquet", index=False)
    if tune is not None:
        pd.DataFrame(tune).to_parquet(OUT / f"tune-{name}.parquet", index=False)
    pd.DataFrame(receipts).to_csv(OUT / f"fit-{name}.csv", index=False)
