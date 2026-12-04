"""Reconstruct fixed outcome definitions from the native and parity price tapes."""
from pathlib import Path
import numpy as np
import pandas as pd

from replay import BASE, HERE, MIN, APRIL, MAY, DEC, tape, donor_matrix, project, consistent, sha
from common import RT, months, pq, dump
from history import load_panel
from data import TARGETS, path_targets

OUT = RT / "binance-parity-followup"
PREV = RT / "program-20261203"
ZIP = RT / "zip-extension"
SCENARIOS = ("original", "parity", "aggregate_checked")
PATH_NAMES = TARGETS[2:]
BAR_NAMES = ("high-low-range", "maximum-up", "maximum-down", "minute-realized-volatility", "time-to-one-vol-barrier")


def native_tapes():
    proxy_path = BASE / "proxy-minutes.parquet"
    manifest = pd.read_json(HERE / "ARTIFACTS.json", typ="series")
    assert sha(proxy_path) == manifest["members"][str(proxy_path.relative_to(HERE.parents[1]))]["sha256"]
    p = load_panel()
    start, native, aggregate = tape(p)
    proxy = pd.read_parquet(proxy_path)
    assert not proxy.duplicated(["coin", "minute"]).any()
    ids = pd.Categorical(proxy.coin, categories=p["coins"]).codes
    i = (proxy.minute.to_numpy() - start) // MIN
    assert (ids >= 0).all() and (native["available_at"][i, ids] == 0).all()
    return p, start, native, aggregate, proxy, i, ids


def price_view(native, proxy, i, ids, allowed):
    x = {name: v.copy() for name, v in native.items()}
    at = (i[allowed], ids[allowed])
    for name in ("open", "high", "low", "close"):
        x[name][at] = proxy.loc[allowed, name]
    x["available_at"][at] = proxy.loc[allowed, "minute"] + MIN
    return x


def path_labels(p, start, x):
    time = p["origin"]
    use = np.flatnonzero((time >= APRIL) & (time < DEC))
    o = time[use]
    first = (o - start) // MIN + 1
    out = {}
    ready = {}
    for batch in np.array_split(first, 1 + len(first) // 1600):
        for name, (y, t) in path_targets(x, batch).items():
            out.setdefault(name, []).append(y.astype(np.float32))
            ready.setdefault(name, []).append(t)
    return use, {k: np.concatenate(v) for k, v in out.items()}, {k: np.concatenate(v) for k, v in ready.items()}


def converted(p, start, native, aggregate, proxy, i, ids):
    original_y = np.load(PREV / "targets.npy", mmap_mode="r")
    original_t = np.load(PREV / "ready.npy", mmap_mode="r")
    use, orig_y, orig_t = path_labels(p, start, native)
    for k in PATH_NAMES:
        j = TARGETS.index(k)
        np.testing.assert_array_equal(orig_y[k], original_y[use, :, j])
        np.testing.assert_array_equal(orig_t[k], original_t[use, :, j])

    o = p["origin"][use]
    mat = (o - start) // MIN
    b = mat // 5
    past = aggregate["close"][b - 1]
    past_clock = aggregate["available_at"][b - 1]
    valid_past = np.isfinite(past) & (past_clock <= o[:, None] + 1000)
    orig = np.load(ZIP / "path-risk" / "outcomes.npz")
    old_bar = orig["targets"][use]
    old_rec = orig["receipts"][use]
    old_barrier = orig["barrier"][use]
    vol = np.load(ZIP / "vol.npy", mmap_mode="r")[use]
    output = {"origin": o, "asset": np.arange(len(p["coins"])), "row": use}
    output["original_label"], output["original_ready"] = original_y[use], original_t[use]
    output["original_bar"], output["original_bar_ready"] = old_bar, old_rec
    output["original_timing"] = old_barrier

    for scenario in SCENARIOS[1:]:
        accepted = np.ones(len(i), dtype=bool) if scenario == "parity" else ~proxy.rejected_by_official_aggregate.to_numpy()
        x = price_view(native, proxy, i, ids, accepted)
        _, y, ready = path_labels(p, start, x)
        main_y, main_ready = output["original_label"].copy(), output["original_ready"].copy()
        for k in PATH_NAMES:
            j = TARGETS.index(k)
            got = np.isfinite(main_y[:, :, j])
            np.testing.assert_array_equal(y[k][got], main_y[:, :, j][got])
            np.testing.assert_array_equal(ready[k][got], main_ready[:, :, j][got])
            add = ~got & np.isfinite(y[k])
            main_y[:, :, j][add] = y[k][add]
            main_ready[:, :, j][add] = ready[k][add]

        bar_rows = mat[:, None] + np.arange(5)
        highs, lows, closes = (x[k][bar_rows] for k in ("high", "low", "close"))
        consumed = x["available_at"][bar_rows]
        full = (consumed > 0).all(axis=1)
        uses_proxy = (consumed > 0) & (native["available_at"][bar_rows] == 0)
        usable = full & uses_proxy.any(axis=1) & valid_past
        end_uses_proxy = uses_proxy[:, -1]
        is_known5 = np.isfinite(main_y[:, :, 0])
        eligible_close = valid_past & end_uses_proxy & ~is_known5
        with np.errstate(divide="ignore", invalid="ignore"):
            y5 = (1e4 * np.log(closes[:, -1] / past)).astype(np.float32)
            max_high = highs.max(axis=1)
            min_low = lows.min(axis=1)
            bar_outcome = [1e4 * np.log(max_high / min_low), np.maximum(0, 1e4 * np.log(max_high / past)),
                           np.maximum(0, 1e4 * np.log(past / min_low))]
            increments = np.diff(np.log(np.concatenate((past[:, None, :], closes), axis=1)), axis=1)
            bar_outcome.append(1e4 * np.sqrt((increments ** 2).sum(axis=1)))
            hit = 1e4 * np.maximum(np.log(highs / past[:, None, :]), np.log(past[:, None, :] / lows)) >= vol[:, None, :]
        for j, t in enumerate((y5, np.abs(y5))):
            main_y[:, :, j][eligible_close] = t[eligible_close]
            main_ready[:, :, j][eligible_close] = consumed[:, -1][eligible_close]

        bar, rec, timing = old_bar.copy(), old_rec.copy(), old_barrier.copy()
        timed = usable & (timing < 0)
        for j, yb in enumerate(bar_outcome):
            add = (usable if j < 3 else timed) & ~np.isfinite(bar[:, :, j])
            bar[:, :, j][add] = yb[add]
        for j in (0, 1):
            add = (usable if j == 0 else timed) & (rec[:, :, j] == 0)
            rec[:, :, j][add] = consumed.max(axis=1)[add]
        delay = np.where(hit.any(axis=1), hit.argmax(axis=1) + 1, 6)
        timing[timed] = delay[timed]
        output[scenario + "_label"], output[scenario + "_ready"] = main_y, main_ready
        output[scenario + "_bar"], output[scenario + "_bar_ready"], output[scenario + "_timing"] = bar, rec, timing
    return output


def april(p, start, native, aggregate):
    donor = donor_matrix(start, native["open"].shape, p["coins"])
    x, filled, _ = project(start, native, donor, first=APRIL, stop=MAY)
    strict, _, _, _ = consistent(native, x, filled, aggregate)
    r = {}
    for tag, a in zip(SCENARIOS, (native, x, strict)):
        ids = np.flatnonzero((p["origin"] >= APRIL) & (p["origin"] < MAY))
        starts = (p["origin"][ids] - start)//MIN + 1
        pieces = [path_targets(a, k)["rv60"] for k in np.array_split(starts, 1 + len(starts)//1600)]
        r[tag + "_label"] = np.concatenate([k[0] for k in pieces]).astype(np.float32)
        r[tag + "_ready"] = np.concatenate([k[1] for k in pieces])
    r["origin"] = p["origin"][ids]
    np.savez_compressed(OUT / "april-labels.npz", **r)


def main():
    OUT.mkdir(exist_ok=True)
    inputs = native_tapes()
    output = converted(*inputs)
    out = OUT / "labels.npz"
    np.savez_compressed(out, **output)
    dump(OUT / "label-receipt.json", {"sha256": sha(out), "price_proxy_sha256": sha(BASE / "proxy-minutes.parquet"),
        "original_paths_verified": True, "first_ms": int(output["origin"][0]), "last_ms": int(output["origin"][-1]),
        "targets": TARGETS, "intrabar_targets": BAR_NAMES, "scenarios": SCENARIOS})
    print("Fixed outcome tapes saved", flush=True)
    april(*inputs[:4])
    print("April-only gate outcome tapes saved", flush=True)


if __name__ == "__main__":
    main()
