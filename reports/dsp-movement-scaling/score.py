"""Score identical warning clocks and compare paired daily and missing-outcome results."""
import numpy as np
import pandas as pd

from warning_data import FULL_PRICE, OUT, STAGES, capacity, frame
from pattern_score import compare_bounds, counts, paired_blocks
from study_common import label_alerts, reference

SOURCES = ("scaling", "features", "ranking", "legacy")
ARCHIVED = ("distance", "patterns", "energy", "frozen")


def comparisons():
    result = []
    for features in ("distance", "price"):
        for k in ("600k", "all"):
            for size in ("small", "large"):
                result.append((f"{features}_{k}_{size}", f"{features}_180k_{size}"))
        for k in ("180k", "600k", "all"):
            result.append((f"{features}_{k}_large", f"{features}_{k}_small"))
    result.extend((f"price_{k}_{s}", f"distance_{k}_{s}")
                  for k in ("180k", "600k", "all") for s in ("small", "large"))
    result.extend((n, ref) for n, ref in (
        ("price_all_large", "patterns"), ("price_600k_small", "patterns"),
        ("volume_flag", FULL_PRICE), ("volume", "volume_flag"), ("volume", FULL_PRICE),
        ("energy_flags", FULL_PRICE), ("energy_values", "energy_flags"), ("energy_values", FULL_PRICE),
        ("peer", FULL_PRICE), ("mlp_point", FULL_PRICE), ("mlp_rank", "mlp_point"),
        ("mlp_rank", FULL_PRICE), ("calibration_contract", "calibration_global"),
        ("window_sum", FULL_PRICE), ("window_sum_raw", FULL_PRICE),
    ))
    for d in (1, 2):
        control = f"stack_control_delay{d}"
        result.append((control, FULL_PRICE))
        for candidate in ("legacy_timing", "legacy_rv", "legacy_size", "legacy_all"):
            result.extend(((f"{candidate}_delay{d}", control), (f"{candidate}_delay{d}", FULL_PRICE)))
    return result


def main():
    outer = frame("outer")
    panes = [pd.read_parquet(OUT / f"scores-{s}.parquet") for s in SOURCES]
    for pane in panes:
        assert len(pane) == len(outer) and np.isfinite(pane.to_numpy()).all()
    scores = pd.concat([outer[["origin", "asset", "stage", *ARCHIVED]], *panes], axis=1)
    scores.to_parquet(OUT / "opportunity-scores.parquet", index=False, compression="zstd")
    arms = [*ARCHIVED, *(n for pane in panes for n in pane.columns)]
    scored = {}
    for arm in arms:
        win = capacity.winners(scores, arm)
        alert = label_alerts(outer.loc[win.index, outer.columns.difference(ARCHIVED)])
        assert np.array_equal(alert.origin.unique(), np.sort(outer.origin.unique()))
        assert not alert.origin.duplicated().any()
        scored[arm] = alert.assign(arm=arm, policy="matched_clocks",
                                   score=scores.loc[alert.index, arm].to_numpy())
    for arm, expected in zip(ARCHIVED, (1401, 1428, 1448, 1126)):
        assert int(scored[arm].status.eq("catch").sum()) == expected
    for new, old in (("price_180k_small", "patterns"), ("distance_180k_small", "distance"),
                     ("calibration_global", FULL_PRICE)):
        np.testing.assert_array_equal(scored[new][["origin", "asset"]], scored[old][["origin", "asset"]])
    alerts = pd.concat(scored.values(), ignore_index=True)
    alerts.to_parquet(OUT / "alerts.parquet", index=False, compression="zstd")

    dates = pd.read_csv(OUT / "dates.csv").set_index("day")
    by_asset = reference().drop_duplicates("asset").set_index("asset").asset_name
    summary, slices, daily = [], [], []
    for arm, g in scored.items():
        for scope in ("all", *STAGES):
            x = g if scope == "all" else g[g.stage.eq(scope)]
            day_count = len(dates) if scope == "all" else int(dates.stage.eq(scope).sum())
            caught = x[x.status.eq("catch")]
            summary.append(dict(arm=arm, scope=scope, **counts(x, day_count, np.nan),
                min_lead_median_seconds=((caught.cross_lo - caught.origin - 1000) / 1000).median()))
            groups = {
                "regime": x.high_vol.map({True: "volatile", False: "quiet"}),
                "asset": x.asset.map(by_asset).str.split(":").str[-1],
                "group": np.where(x.asset.map(by_asset).str.split(":").str[-1].isin(["BTC", "ETH", "SOL", "XRP"]),
                                  "core_four", "other_ten"),
                "distance": x.band,
                "window": x.target_bucket.map({-1: "not_identified", 0: "current", 1: "following"}),
                "interior_window": x.target_bucket.map({0: "current", 1: "following"}).where(x.band.eq("interior")),
            }
            for kind, group in groups.items():
                for label, sample in x.groupby(group):
                    slices.append(dict(arm=arm, scope=scope, kind=kind, label=label,
                        alerts=len(sample), catches=int(sample.status.eq("catch").sum()),
                        false=int(sample.status.eq("no_crossing").sum())))
        daily.append(g.assign(catch=g.status.eq("catch"), false=g.status.eq("no_crossing"),
                              issued=1).groupby("day")[["catch", "false", "issued"]].sum()
                     .reindex(dates.index, fill_value=0).assign(arm=arm).reset_index())

    bounds, intervals = [], []
    for candidate, comparator in comparisons():
        a, b = [scored[name] for name in (candidate, comparator)]
        joined = pd.concat((a, b), ignore_index=True)
        for scope in ("all", *STAGES):
            key = np.ones(len(joined), bool) if scope == "all" else joined.stage.eq(scope)
            row = compare_bounds(joined, candidate, comparator, key)
            if row["shared_alerts"] == int(key.sum() // 2):
                assert row["observed"] == 0
                row.update(lower=0, upper=0)
            bounds.append(dict(scope=scope, **row))
        intervals.extend(paired_blocks(dates, a, b))
    for k, rows in (("scorecard", summary), ("slices", slices), ("daily", pd.concat(daily)),
                    ("bounds", bounds), ("intervals", intervals)):
        pd.DataFrame(rows).drop(columns="recall", errors="ignore").to_csv(OUT / f"{k}.csv", index=False)
    print(f"Verified the published references and {len(arms)} arms with 5,098 alerts each.", flush=True)


if __name__ == "__main__":
    main()
