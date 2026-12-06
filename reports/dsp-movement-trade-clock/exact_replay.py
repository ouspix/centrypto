"""Validate historical ticks against native bars and replay unchanged alerts."""
import gzip
import json

import numpy as np
import pandas as pd

from trade_input import CACHE, HERE, OUT, PRIMARY, UNCERTAIN, decisions, sha, verified
from warning_data import DAY, KEY, MIN, capacity, one
from catalog import episodes
from study_common import audit, label_alerts, reference
from pattern_score import compare_bounds, paired_blocks
from data import NATIVE
from paired_bounds import paired
from common import checked_patch

PERIOD = 5 * MIN
CANDLES = ["open", "high", "low", "close", "volume"]
DATE_COLS = ["origin", "asset", "stage", "date", "symbol"]


def native_values(windows):
    required = (
        windows[KEY + ["symbol"]].merge(pd.DataFrame({"offset": np.arange(5) * MIN}), how="cross")
        .assign(timestamp=lambda r: r.origin + r.offset,
                instrument_id=lambda r: "hyperliquid:mainnet:perp:" + r.symbol)
    )
    cols = ["instrument_id", "timestamp", *CANDLES]
    native = pd.read_parquet(NATIVE, columns=cols, filters=[
        ("timestamp", ">=", int(required.timestamp.min())),
        ("timestamp", "<=", int(required.timestamp.max())),
    ])
    fix = pd.read_parquet(checked_patch(), columns=cols)
    key = ["instrument_id", "timestamp"]
    assert not native.duplicated(key).any() and not fix.duplicated(key).any()
    # The patch contains older-outcome corrections admitted in the inherited native tape.
    patch = required.merge(fix, how="inner", on=key, validate="one_to_one")
    observed = required.merge(native, how="left", on=key, validate="one_to_one")
    observed = observed.set_index(key)
    observed.update(patch.set_index(key)[CANDLES])
    return {(o, a): g.sort_values("offset")[CANDLES].to_numpy(dtype=float)
            for (o, a), g in observed.groupby(KEY, sort=False)}


def official_values():
    raw = one.RT / "november-gap/raw"
    native = pd.read_csv(HERE.parent / "dsp-desk-validation/evidence/alert-trade-sources.csv")
    case_folder = one.RT / "offline-20261202/economics/raw"
    rows = []
    for path in sorted(raw.glob("5m-*.json")):
        rows.extend(json.loads(path.read_text())["rows"])
    for row in native[native.admissible].itertuples():
        path = case_folder / f"native-{row.coin}-{row.origin}-5m.json"
        if path.is_file():
            rows.extend(json.loads(path.read_text()).get("rows", []))
    out = {}
    for r in rows:
        key = (int(r["t"]), r["s"])
        if r["i"] != "5m" or key[0] % PERIOD or int(r["T"]) != key[0] + PERIOD - 1:
            continue
        row = np.array([float(r[k]) for k in ("o", "h", "l", "c", "v", "n")])
        if key in out:
            np.testing.assert_allclose(row, out[key], rtol=0, atol=1e-8)
        out[key] = row
    return out


def local_ticks():
    raw = one.RT / "offline-20261202/economics/raw"
    saved = pd.read_csv(HERE.parent / "dsp-desk-validation/evidence/alert-trade-sources.csv")
    results = {}
    for origin, g in saved.groupby("origin"):
        path = raw / f"sqd-{origin}.ndjson.gz"
        digest = sha(path)
        assert g.source_sha256.eq(digest).all()
        names = set(g.coin)
        rows = []
        previous = -1
        with gzip.open(path, "rt") as source:
            for n, line in enumerate(source):
                block = json.loads(line)
                tm = int(block["header"]["timestamp"])
                if previous >= 0:
                    assert int(block["header"]["number"]) == previous + 1
                previous = int(block["header"]["number"])
                if origin <= tm < origin + PERIOD:
                    for m, f in enumerate(block.get("fills", ())):
                        if f["crossed"] and f["coin"] in names:
                            assert tm == int(f["time"])
                            rows.append((f["coin"], tm, float(f["px"]), float(f["sz"]), f["tid"],
                                         n * 100000 + m))
        tape = pd.DataFrame(rows, columns=["coin", "event_ms", "price", "size", "trade_id", "seq"])
        tape = tape.assign(dex="hyperliquid", asset_class="perp", quote_symbol="USDC")
        for (coin, v) in tape.groupby("coin"):
            assert len(v) == int(g.loc[g.coin.eq(coin), "events"].iloc[0])
            results[(origin, coin)] = (v, "SQD local archive", digest)
    return results


def match_ohlcv(ticks, expected):
    if not len(ticks) or not np.isfinite(expected).all():
        return False
    price = ticks.price.to_numpy()
    fitted = np.array([price[0], price.max(), price.min(), price[-1], ticks["size"].sum()])
    return bool(np.allclose(fitted[:4], expected[:4], rtol=0, atol=1e-10)
                and np.isclose(fitted[4], expected[4], rtol=1e-8, atol=1e-8))


def validate(r, ticks, minute, official, only_minute=None):
    if ticks is None:
        return "source_window_unavailable", {}
    t = ticks.sort_values(["event_ms", "seq"])
    if not len(t):
        return "no_trades_in_source_window", {}
    if (t.trade_id.isna().any() or t.trade_id.duplicated().any()
        or not t.coin.eq(r.symbol).all() or not t.dex.eq("hyperliquid").all()
        or not t.asset_class.eq("perp").all() or not t.quote_symbol.eq("USDC").all()
        or not np.isfinite(t[["price", "size"]]).all().all() or not (t[["price", "size"]] > 0).all().all()
        or not t.event_ms.between(r.origin, r.origin + PERIOD - 1).all()):
        return "invalid_trade_identity_or_values", {}
    if not np.isfinite(r.anchor_price) or not np.isfinite(r.band_bp) or r.band_bp <= 0:
        return "frozen_anchor_unavailable", {}
    tm = t.event_ms.to_numpy()
    price = t.price.to_numpy()
    marks = np.log(price / r.anchor_price) * 10000
    hits = np.flatnonzero(np.abs(marks) >= r.band_bp)
    exact = int(tm[hits[0]]) if len(hits) else -1
    i = (exact - r.origin) // MIN if exact >= 0 else 5
    flag = 1 << i
    present = np.isfinite(minute).all(axis=1)
    good = np.array([match_ohlcv(t[t.event_ms.between(r.origin+j*MIN, r.origin+(j+1)*MIN-1)], v)
                     for j, v in enumerate(minute)])
    result = dict(trades=len(t), native_minutes=int(present.sum()), matched_minutes=int(good.sum()),
                  official_present=official is not None, exact_ms=exact,
                  first_trade_id=str(t.trade_id.iloc[hits[0]]) if len(hits) else "", mask=int(flag))
    if only_minute is not None:
        if (r.first_hit_mask != 1 << only_minute or i != only_minute or not good[only_minute]
            or not t.event_ms.between(r.origin + i * MIN, r.origin + (i + 1) * MIN - 1).all()):
            return "singleton_minute_not_verified", result
        method = "native_ohlcv_for_frozen_first_hit_minute"
    elif (present & ~good).any():
        return "native_minute_ohlcv_mismatch", result
    elif official is not None:
        if not (match_ohlcv(t, official[:5]) and len(t) == int(official[5])):
            return "official_ohlcv_or_count_mismatch", result
        method = "official_ohlcv_and_count"
    elif good.all():
        method = "five_native_ohlcv_minutes"
    elif i < 5 and good[:i+1].all():
        method = "native_ohlcv_prefix_through_touch"
    elif i < 5 and r.first_hit_mask == flag and good[i]:
        method = "native_ohlcv_for_frozen_first_hit_minute"
    else:
        return "insufficient_native_completeness", result
    if not r.first_hit_mask & flag:
        return "conflicts_with_frozen_path", result
    at = marks[tm == exact]
    side = "unknown"
    if (at >= r.band_bp).any() != (at <= -r.band_bp).any():
        side = "up" if (at >= r.band_bp).any() else "down"
    return method, dict(**result, side=side)


ACCEPTED = {
    "official_ohlcv_and_count", "five_native_ohlcv_minutes", "native_ohlcv_prefix_through_touch",
    "native_ohlcv_for_frozen_first_hit_minute",
}


def portal_ticks(windows):
    cache = OUT / "portal"
    rows = {}
    for origin in windows.origin.unique():
        receipt = cache / f"{origin}.json"
        if not receipt.is_file():
            continue
        r = json.loads(receipt.read_text())
        if r["status"] != "fetched":
            continue
        path = cache / f"{origin}.parquet"
        assert sha(path) == r["sha256"]
        for coin, v in pd.read_parquet(path).groupby("coin"):
            rows[(origin, coin)] = (v, r["source"], r["sha256"])
    return rows


def portal_singletons(windows):
    cache = OUT / "portal-minutes"
    found = {}
    offsets = {1: 0, 2: 1, 4: 2, 8: 3, 16: 4}
    subset = windows[windows.date.gt("2026-11-17") & windows.first_hit_mask.isin(offsets)]
    for row in subset.itertuples():
        offset = offsets[row.first_hit_mask]
        minute = row.origin + MIN * offset
        receipt = cache / f"{minute}.json"
        if not receipt.is_file():
            continue
        rec = json.loads(receipt.read_text())
        if rec["status"] != "fetched" or row.symbol not in rec["symbols"]:
            continue
        path = cache / f"{minute}.parquet"
        assert sha(path) == rec["sha256"]
        d = pd.read_parquet(path)
        v = d[d.coin.eq(row.symbol)]
        if len(v):
            found[(row.origin, row.symbol)] = (v, rec["source"], rec["sha256"], offset)
    return found


def tardis_ticks():
    cache = OUT / "tardis"
    receipt = cache / "receipts.json"
    if not receipt.is_file():
        return {}
    rows = {}
    for rec in json.loads(receipt.read_text()):
        if rec["status"] != "fetched":
            continue
        path = cache / f'{rec["symbol"]}.parquet'
        assert sha(path) == rec["selected_sha256"]
        for key, v in pd.read_parquet(path).groupby(["origin", "coin"]):
            rows[key] = (v, rec["source"], rec["selected_sha256"])
    return rows


def ironflow_ticks(date):
    cache = OUT / "ironflow"
    receipt = cache / f"{date}.json"
    if not receipt.is_file():
        return {}
    rec = json.loads(receipt.read_text())
    if rec["status"] != "fetched":
        return {}
    path = cache / f"{date}.parquet"
    assert sha(path) == rec["selected_sha256"]
    return {key: (g, rec["source"], rec["selected_sha256"])
            for key, g in pd.read_parquet(path).groupby(["origin", "coin"])}


def amendments(ref, windows):
    metadata = ref.merge(windows[KEY + ["date", "symbol"]], on=KEY, validate="one_to_one")
    native = native_values(windows)
    official = official_values()
    local = local_ticks()
    fallback = tardis_ticks()
    fallback.update(portal_ticks(windows))
    singletons = portal_singletons(windows)
    rows = []
    for date, part in metadata.groupby("date", sort=True):
        receipt = CACHE / f"{date}.json"
        rec = json.loads(receipt.read_text()) if receipt.is_file() else {"status": "date_unavailable"}
        source_rows = {}
        if rec["status"] == "fetched":
            file = CACHE / f"{date}.parquet"
            assert sha(file) == rec["selected_sha256"]
            source_rows = dict(tuple(pd.read_parquet(file).groupby(["origin", "coin"], sort=False)))
        secondary = ironflow_ticks(date)
        for r in part.itertuples():
            key = (r.origin, r.asset)
            info = dict(origin=r.origin, asset=r.asset, date=date, symbol=r.symbol,
                        old_mask=r.first_hit_mask, old_status=r.status, source="", source_sha256="")
            key_symbol = r.origin, r.symbol
            if r.exact_cross:
                method, result = "existing_exact_cross", {}
            elif r.conflict:
                method, result = "frozen_source_conflict", {}
            else:
                ticks, source, digest = (
                    source_rows.get(key_symbol), rec.get("source", ""), rec.get("selected_sha256", ""))
                if ticks is None and key_symbol in fallback:
                    ticks, source, digest = fallback[key_symbol]
                if key_symbol in local and (ticks is None or rec["status"] != "fetched"):
                    ticks, source, digest = local[key_symbol]
                method, result = validate(r, ticks, native[key], official.get(key_symbol))
                if key_symbol in secondary and method not in ACCEPTED:
                    retry_ticks, retry_source, retry_digest = secondary[key_symbol]
                    retry, retry_result = validate(r, retry_ticks, native[key], official.get(key_symbol))
                    if retry in ACCEPTED or ticks is None:
                        method, result = retry, retry_result
                        ticks, source, digest = retry_ticks, retry_source, retry_digest
                if key_symbol in singletons and method not in ACCEPTED:
                    retry_ticks, retry_source, retry_digest, offset = singletons[key_symbol]
                    retry, retry_result = validate(r, retry_ticks, native[key], official.get(key_symbol),
                                                   only_minute=offset)
                    if retry in ACCEPTED or ticks is None:
                        method, result = retry, retry_result
                        ticks, source, digest = retry_ticks, retry_source, retry_digest
                info.update(source=source, source_sha256=digest)
                if ticks is None and rec["status"] != "fetched":
                    method = rec["status"]
            rows.append(dict(**info, method=method, accepted=method in ACCEPTED, **result))
    return pd.DataFrame(rows)


def revised_catalog(ref, repairs):
    f = ref.set_index(KEY, verify_integrity=True).copy()
    accepted = repairs[repairs.accepted].set_index(KEY, verify_integrity=True)
    time = accepted.exact_ms.astype("int64")
    f.loc[accepted.index, "first_hit_mask"] = accepted["mask"].astype("int16")
    f.loc[accepted.index, "status"] = np.where(time.ge(0), "hit", "clear")
    f.loc[accepted.index, "side"] = accepted.side
    for name in ("cross_lo", "cross_hi", "first_trade_hit_ms"):
        f.loc[accepted.index, name] = time
    f.loc[accepted.index, "exact_cross"] = time.ge(0)
    return episodes(f.reset_index())[0]


def replay(a, ref, panel):
    keys = a[KEY + ["stage"]].drop_duplicates().reset_index(drop=True)
    outputs = []
    for stage, part in keys.groupby("stage"):
        y = audit(part, ref[ref.stage.eq(stage)], panel, stage)
        outputs.append(part.join(y))
    d = pd.concat(outputs, ignore_index=True)
    inherited = ["arm", "policy", *KEY, "stage", "score", "band", "high_vol", "norm_displacement"]
    regraded = a[inherited].merge(d, on=KEY + ["stage"], how="left", validate="many_to_one")
    return pd.concat([label_alerts(x) for _, x in regraded.groupby("arm")], ignore_index=True)


def evaluate(before, after, old, updated):
    dates = before[["day", "stage"]].drop_duplicates().set_index("day").sort_index()
    result = []
    for label, a in (("original", before), ("trade_replay", after)):
        for arm, x in a.groupby("arm"):
            for scope in ("all", "confirmation", "reserve"):
                g = x if scope == "all" else x[x.stage.eq(scope)]
                result.append(dict(run=label, arm=arm, scope=scope, alerts=len(g),
                    catches=int(g.status.eq("catch").sum()), certified=int(g.certified_lower.sum()),
                    alarms=int(g.status.eq("no_crossing").sum()),
                    uncertain=int(g.status.isin(UNCERTAIN).sum()),
                    short=int(g.status.eq("definite_short_lead").sum()),
                    duplicate=int(g.status.eq("duplicate").sum())))
    pd.DataFrame(result).to_csv(OUT / "scorecard.csv", index=False)
    pd.DataFrame(paired_blocks(dates, after[after.arm.eq(PRIMARY[1])],
                             after[after.arm.eq(PRIMARY[0])])).to_csv(OUT / "primary-intervals.csv", index=False)
    bounds = []
    for label, x, ref in (("original", before, old), ("trade_replay", after, updated)):
        for scope in ("all", "confirmation", "reserve"):
            key = np.ones(len(x), bool) if scope == "all" else x.stage.eq(scope)
            lo, hi, details = paired(ref, x[key], PRIMARY[1], PRIMARY[0])
            details.to_csv(OUT / f"bucket-bounds-{label}-{scope}.csv", index=False)
            bounds.append(dict(run=label, scope=scope, paired_lower=lo, paired_upper=hi,
                               **compare_bounds(x, PRIMARY[1], PRIMARY[0], key)))
    pd.DataFrame(bounds).to_csv(OUT / "primary-bounds.csv", index=False)
    join = before[["arm", *KEY, "stage", "status"]].merge(
        after[["arm", *KEY, "status"]], on=["arm", *KEY], suffixes=("_old", "_new"), validate="one_to_one")
    join.groupby(["arm", "stage", "status_old", "status_new"]).size().rename("alerts").to_csv(
        OUT / "status-transitions.csv")
    return join


def main():
    before = decisions()
    verified(one.PRIOR / "event-opportunities.parquet", "dsp-movement-detection")
    old = reference().query("stage!='tune'")
    windows = pd.read_csv(OUT / "request-windows.csv")
    fixes = amendments(old, windows)
    fixes.to_csv(OUT / "recovery-ledger.csv", index=False)
    print(fixes.groupby(["date", "accepted"]).size().groupby("accepted").sum().to_dict(), flush=True)
    updated = revised_catalog(old, fixes)
    ref = old.merge(updated, on=KEY, suffixes=("_old", "_new"), validate="one_to_one")
    changed = (ref.status_old.ne(ref.status_new) | ref.cross_lo_old.ne(ref.cross_lo_new) |
               ref.cross_hi_old.ne(ref.cross_hi_new) | ref.episode_start_old.ne(ref.episode_start_new) |
               ref.proved_episode_start_old.ne(ref.proved_episode_start_new))
    ref[changed].to_parquet(OUT / "catalog-changes.parquet", index=False, compression="zstd")
    panel, *_ = one.panel_and_labels()
    a0 = replay(before, old, panel)
    a1 = replay(before, updated, panel)
    ord_cols = ["arm", *KEY]
    for g in (a0, a1):
        for k in ("score",):
            np.testing.assert_array_equal(g.sort_values(ord_cols)[k], before.sort_values(ord_cols)[k])
        np.testing.assert_array_equal(g.sort_values(ord_cols)[ord_cols], before.sort_values(ord_cols)[ord_cols])
    np.testing.assert_array_equal(a0.sort_values(ord_cols).status, before.sort_values(ord_cols).status)
    a1.to_parquet(OUT / "replayed-alerts.parquet", index=False, compression="zstd")
    evaluate(before, a1, old, updated)


if __name__ == "__main__":
    main()
