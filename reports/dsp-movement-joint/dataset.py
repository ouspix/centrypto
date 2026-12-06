"""Rebuild eligible one-minute features and interval-censored first-coin races."""
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "dsp-movement-trade-clock"))
from exact_replay import revised_catalog
from trade_input import verified
from warning_data import OUT as SCALING, capacity, frame, matrix, one
from catalog import episodes, make_stage
from study_common import KEY, MIN, PERIOD, STAGES, audit, key_of, reference

OUT = one.RT / "movement-joint"
CLOCK = one.RT / "movement-trade-clock"
INF = np.int64(2**60)
NO_ACTION = 14
TAGS = ("train", "tune", "outer")


def save_json(name, data):
    (OUT / name).write_text(json.dumps(data, indent=2) + "\n")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def groups(f):
    clocks, group = np.unique(f.origin.to_numpy(), return_inverse=True)
    asset = f.asset.to_numpy(dtype=int)
    ids = np.full((len(clocks), 14), -1, np.int32)
    ids[group, asset] = np.arange(len(f))
    assert (ids >= 0).sum() == len(f)
    return clocks, group, ids


def candidates(f, catalog):
    """Bounds for first possible and guaranteed starts; never impose a cross-coin order."""
    lookup = catalog.set_index(key_of(catalog.origin, catalog.asset), verify_integrity=True)
    origin = f.origin.to_numpy()
    begin = origin + 1000
    end = origin + PERIOD
    earliest = np.full(len(f), INF)
    guarantee = earliest.copy()
    observed_lo = earliest.copy()
    feasible_up = earliest.copy()
    feasible_down = earliest.copy()
    episode = np.zeros(len(f), np.int32)
    side = np.full(len(f), -1, np.int8)
    for j in (0, 1):
        parent = origin // PERIOD * PERIOD + j * PERIOD
        r = lookup.reindex(key_of(parent, f.asset))
        scope = f[f"bucket{j}"].to_numpy()
        inside = scope >= 3
        absent = (scope == 3) | (scope == 4)
        possible = inside & (r.possible_episode_start.eq(True).to_numpy() | absent)
        mask = np.where(absent, 63, r.first_hit_mask.fillna(0)).astype(int)
        exact = r.exact_cross.eq(True).to_numpy() & ~absent
        ts = r.first_trade_hit_ms.fillna(-1).to_numpy(np.int64)
        up = r.side.eq("up").to_numpy() & ~absent
        down = r.side.eq("down").to_numpy() & ~absent
        # A disjoint set of minute bins may straddle either edge of a decision window.
        for k in range(5):
            lo = np.where(exact, ts, parent + MIN*k)
            hi = np.where(exact, ts, parent + MIN*(k+1)-1)
            exists = possible & ((mask & (1 << k)) != 0) & (hi >= begin) & (lo < end)
            left = np.maximum(begin, lo)
            earliest = np.minimum(earliest, np.where(exists, left, INF))
            actionable = exists & (hi >= begin + MIN)
            left = np.maximum(left, begin + MIN)
            feasible_up = np.minimum(feasible_up, np.where(actionable & ~down, left, INF))
            feasible_down = np.minimum(feasible_down, np.where(actionable & ~up, left, INF))
        lo = r.cross_lo.fillna(-1).to_numpy(np.int64)
        hi = r.cross_hi.fillna(-1).to_numpy(np.int64)
        sure = inside & ~absent & r.proved_episode_start.eq(True).to_numpy() & (lo >= begin) & (hi < end)
        take = sure & (hi < guarantee)
        observed_lo[take], guarantee[take] = lo[take], hi[take]
        episode[take] = r.episode.fillna(0).to_numpy(np.int32)[take]
        side[take] = np.select([up[take], down[take]], [1, 0], default=-1)
    return earliest, guarantee, observed_lo, episode, side, feasible_down, feasible_up


def races(f, catalog):
    t, group, ids = groups(f)
    a = f.asset.to_numpy(int)
    early, sure, lo, ep, side, down, up = candidates(f, catalog)
    earliest = np.full(ids.shape, INF)
    earliest[group, a] = early
    ordered = np.sort(earliest, axis=1)
    other = np.where(early == ordered[group, 0], ordered[group, 1], ordered[group, 0])
    # A possible earlier start on the same asset in a previous bucket also prevents proof.
    winner = (sure < other) & (early == lo) & (sure < INF)
    cert = np.full(len(t), -1, np.int8)
    cert[ordered[:, 0] == INF] = NO_ACTION
    lead = f.origin.to_numpy() + 1000 + MIN
    winner_on_time = winner & (lo >= lead)
    # Any guaranteed start before the lead cutoff rules out every actionable first call.
    cert[group[sure < lead]] = NO_ACTION
    cert[group[winner_on_time]] = a[winner_on_time]
    signed = np.full(len(t), -1, np.int8)
    signed[group[winner_on_time]] = side[winner_on_time]
    event = np.zeros(len(t), np.int32)
    event[group[winner_on_time]] = ep[winner_on_time]
    ceiling = np.full(len(t), INF)
    np.minimum.at(ceiling, group, sure)
    cand = pd.DataFrame(dict(origin=f.origin, asset=a, possible_down=(down < INF) & (down <= ceiling[group]),
                             possible_up=(up < INF) & (up <= ceiling[group])))
    # When one coin is certified, all other coin guesses are impossible even with unknown side.
    for s, name in enumerate(("possible_down", "possible_up")):
        known = cert[group] >= 0
        cand.loc[known, name] = ((cert[group] == a) & ((signed[group] < 0) | (signed[group] == s)))[known]
    clock = pd.DataFrame(dict(origin=t, winner=cert, side=signed, episode=event,
                              empty=ordered[:, 0] == INF, short=ceiling < t + 1000 + MIN))
    return clock, cand


def lag_features(t0, log, ranges, f):
    # A close/range is admitted by native_features only on timely receipt by that minute close +1s.
    a = f.asset.to_numpy(int)
    last = (f.origin.to_numpy() - t0) // MIN - 1
    assert (last >= 15).all()
    result = []
    for k in range(16):
        ix = last-k
        r = np.where(ix > 0, (log[ix,a]-log[np.maximum(ix-1,0),a])*10000, np.nan)
        result += [r, ranges[ix,a]]
    return np.column_stack(result).astype("float32")


def designs(tag, f, t0, log, ranges):
    x = lag_features(t0, log, ranges, f)
    group = pd.Series(f.origin.to_numpy())
    peer = []
    for v in x[:, :2].T:
        g = pd.Series(v).groupby(group)
        count = g.transform("count").to_numpy() - np.isfinite(v)
        total = g.transform("sum").to_numpy() - np.nan_to_num(v)
        peer.append(np.divide(total, count, out=np.full_like(v,np.nan), where=count > 0))
    return np.column_stack((matrix(tag, "price"), x, *peer)).astype("float32")


def side_labels(f, catalog):
    s = catalog[catalog.episode_start].set_index("episode", verify_integrity=True).side
    v = f.episode.map(s).map({"down": 0, "up": 1})
    return np.where(f.target.eq(1), v.fillna(-1), -1).astype("int8")


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    checks = {}
    manifest = json.loads((HERE.parent / "dsp-movement-scaling/evidence/input-verification.json").read_text())
    for name, val in manifest.items():
        assert digest(ROOT/name) == val["sha256"], name
        checks[name] = val["sha256"]
    for folder, path in (("dsp-movement-scaling", SCALING/"opportunity-scores.parquet"),
                         ("dsp-movement-trade-clock", CLOCK/"recovery-ledger.csv"),
                         ("dsp-movement-trade-clock", CLOCK/"replayed-alerts.parquet")):
        verified(path, folder)
        checks[str(path.relative_to(ROOT))] = digest(path)
    panel, splits, y, known = one.panel_and_labels()
    source = capacity.replay.tape(panel)
    t0, x, _ = source
    log, _, ranges = one.native_features(t0, x)
    raw, _, _ = make_stage(panel, splits, y, known, source, {}, "train", np.full(14, np.inf))
    train_ref, _ = episodes(raw)
    ref = reference()
    old = ref[ref.stage.isin(STAGES)]
    corrected = revised_catalog(old, pd.read_csv(CLOCK/"recovery-ledger.csv"))
    for tag, catalog in zip(TAGS, (train_ref, ref[ref.stage.eq("tune")], corrected)):
        f = frame(tag)
        for path in (SCALING/f"{tag}.parquet", SCALING/f"{tag}-price.npy"):
            checks[str(path.relative_to(ROOT))] = digest(path)
        # Verify scratch alignment against the immutable scaling tape for outer inference.
        fit = designs(tag, f, t0, log, ranges)
        assert np.array_equal(f.asset, fit[:,0]) and np.array_equal(f.offset, fit[:,1])
        np.save(OUT/f"{tag}-x.npy", fit)
        clock, feasible = races(f, catalog)
        clock.to_parquet(OUT/f"{tag}-races.parquet", index=False)
        if tag == "outer":
            c0, p0 = races(f, old)
            c0.to_parquet(OUT/"minute-races.parquet", index=False)
            p0.to_parquet(OUT/"minute-possible.parquet", index=False)
            feasible.to_parquet(OUT/"outer-possible.parquet", index=False)
            adjusted = []
            for stage, g in f.groupby("stage"):
                adjusted.append(g[KEY+["stage"]].join(audit(g, catalog[catalog.stage.eq(stage)], panel, stage)))
            pd.concat(adjusted).sort_index().to_parquet(OUT/"outer-graded.parquet", index=False)
        else:
            np.save(OUT/f"{tag}-side.npy", side_labels(f, catalog))
        print("Prepared", tag, len(f), "rows", len(clock), "clocks", flush=True)
    save_json("input-hashes.json", checks)


if __name__ == "__main__":
    main()
