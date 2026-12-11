"""Replay native endpoint times and the range of prices at each first millisecond."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import fcntl

import numpy as np
import pandas as pd

from dense_panel import ar, OUT, EVID, HORIZONS, CUTS, FUNDING_VALUATION, setup_dirs, hashes
from payoff_eval import account
from panel import payoff
from economics import prints, paired, print_extract
from shared import block_interval


def orders_and_days(portfolio, modes):
    q = portfolio[(portfolio.fit.isin(modes)) & (portfolio.policy == "all") &
                  (portfolio.scenario == "base")].copy()
    req = pd.concat([q[["origin", "coin"]].assign(minute=q.origin),
                     q[["origin", "coin"]].assign(minute=q.origin + q.horizon * ar.MIN)])
    req["symbol"] = np.array(ar.COINS)[req.coin.astype(int)]
    req["bucket"] = req.minute // (5 * ar.MIN) * (5 * ar.MIN)
    req["date"] = pd.to_datetime(req.bucket, unit="ms", utc=True).dt.strftime("%Y-%m-%d")
    keys = req[["date", "bucket", "symbol"]].drop_duplicates().sort_values(["date", "bucket", "symbol"])
    return q, dict(tuple(keys.groupby("date", sort=True)))


@dataclass(frozen=True)
class Endpoint:
    status: str
    time: float = np.nan
    low: float = np.nan
    high: float = np.nan


def first_endpoint(archive, symbol, minute, offset, cutoff):
    start = minute + offset
    end = min(minute + ar.MIN, cutoff)
    if start >= end:
        return Endpoint("immature")
    segment = archive.segment(symbol, minute)
    if segment is None:
        return Endpoint("missing")
    if isinstance(segment, str):
        return Endpoint("conflict")
    times, prices, _ = segment
    first, stop = np.searchsorted(times, [start, end])
    if first == stop:
        return Endpoint("empty" if end == minute + ar.MIN else "immature")
    timestamp = times[first]
    last = min(stop, np.searchsorted(times, timestamp, side="right"))
    tied = prices[first:last]
    assert np.isfinite(tied).all() and (tied > 0).all()
    lo, hi = float(tied.min()), float(tied.max())
    return Endpoint("unique" if lo == hi else "tied", int(timestamp), lo, hi)


def endpoint_evidence(row, archive, book, cutoff):
    symbol = ar.COINS[row.coin]
    entry = first_endpoint(archive, symbol, row.origin, 2000, cutoff)
    exit_ = first_endpoint(archive, symbol, row.origin + row.horizon * ar.MIN, 0, cutoff)
    for endpoint, prior in ((entry, row.entry), (exit_, row.exit)):
        if np.isfinite(prior) and np.isfinite(endpoint.time):
            assert endpoint.low - 1e-10 <= prior <= endpoint.high + 1e-10
    factor = np.nan
    if np.isfinite(entry.time) and np.isfinite(exit_.time):
        factor, _ = book.funding_factor(symbol, entry.time, exit_.time)
    if entry.status == "empty":
        status = "cancelled"
    elif not np.isfinite(entry.time):
        status = entry.status + "_entry"
    elif not np.isfinite(exit_.time):
        status = exit_.status + "_exit"
    elif not np.isfinite(factor):
        status = "unknown_funding"
    elif "tied" in (entry.status, exit_.status):
        status = "bounded"
    else:
        status = "unique"
    return dict(status=status, entry_status=entry.status, exit_status=exit_.status,
                entry_time=entry.time, exit_time=exit_.time, entry_low=entry.low,
                entry_high=entry.high, exit_low=exit_.low, exit_high=exit_.high, factor=factor)


def price_corners(row, slip_bp):
    # For positive entry prices, net is linear in exit and affine in inverse entry.
    entry = np.repeat([row.entry_low, row.entry_high], 2)
    exit_ = np.tile([row.exit_low, row.exit_high], 2)
    values = payoff(entry, exit_, np.asarray(row.factor), 4.5, slip_bp)[0][:, row.side]
    ids = [np.argmin(values), np.argmax(values)]
    return list(zip(entry[ids], exit_[ids]))


def recover_selected(days, mode):
    cache = OUT / ("strict-trade-minutes" if mode == "full" else mode + "-strict-trade-minutes")
    cache.mkdir(exist_ok=True)
    prints.CACHE = print_extract.CACHE = cache
    catalog = print_extract.read_catalog()
    with (OUT / "strict-archive.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        jobs = [(day, keys, catalog.get(day)) for day, keys in days.items()]
        with ThreadPoolExecutor(max_workers=4) as pool:
            for i, (date, state) in enumerate(pool.map(print_extract.extract_day, jobs), 1):
                if i % 10 == 0 or i == len(days):
                    print(i, len(days), date, state, flush=True)


def corner_panels(orders, scenario):
    n = len(orders)
    pair = (n, len(ar.COINS))
    panels = []
    for _ in range(2):
        panel = dict(t=orders.origin.to_numpy(dtype="int64"), cancel=np.zeros(pair, bool))
        for key in ("entry", "entry_ms"):
            panel[key] = np.full(pair, np.nan)
        for key in ("exit", "exit_ms", "factor", "verified_close_ms"):
            panel[key] = np.full((*pair, len(HORIZONS)), np.nan)
        panels.append(panel)
    for i, row in enumerate(orders.itertuples(index=False)):
        has_value = row.status in ("unique", "bounded")
        prices = price_corners(row, 2.5 if scenario == "base" else 5.) if has_value else [(np.nan, np.nan)] * 2
        k = (i, row.coin, row.h)
        for panel, (p1, p2) in zip(panels, prices):
            panel["entry"][i, row.coin] = p1
            panel["exit"][k] = p2
            panel["entry_ms"][i, row.coin] = row.entry_time
            panel["exit_ms"][k] = row.exit_time
            panel["factor"][k] = row.factor
            panel["cancel"][i, row.coin] = row.status == "cancelled"
            if np.isfinite(row.entry_time) and np.isfinite(row.exit_time):
                panel["verified_close_ms"][k] = row.exit_time
    return panels


def main(mode):
    setup_dirs()
    tape = OUT / (mode + "-portfolio.parquet")
    source = pd.read_parquet(tape)
    universe, days = orders_and_days(source, (mode,))
    receipts = []
    if days:
        book = paired.prepare(int(universe.origin.min() - 60 * ar.MIN),
                              int((universe.origin + universe.horizon * ar.MIN).max() + ar.MIN))
        recover_selected(days, mode)
        archive = prints.Archive(days, book)
        # Visit each day once across seeds and models.
        for r in universe.sort_values("origin").itertuples(index=False):
            cutoff = CUTS[4] if r.period == "early" else CUTS[5]
            receipts.append(dict(model=r.model, seed=r.seed, period=r.period, origin=r.origin,
                                 coin=r.coin, horizon=r.horizon, side=r.side, score=r.predicted_bp,
                                 **endpoint_evidence(r, archive, book, cutoff)))
    columns = ["model","seed","period","origin","coin","horizon","side","score","status","entry_status",
               "exit_status","entry_time","exit_time","entry_low","entry_high","exit_low","exit_high","factor"]
    evidence = pd.DataFrame(receipts, columns=columns)
    status_file = EVID / (mode + "-strict-status.csv")
    evidence.to_csv(status_file, index=False)
    rows, ledgers = [], []
    for arm in ("J0", "J1"):
        for seed in (17, 29, 43):
            for ix, period in ((3, "early"), (4, "late")):
                orders = evidence[(evidence.model == arm) & (evidence.seed == seed) &
                                  (evidence.period == period)].copy()
                orders["h"] = orders.horizon.map({h:i for i,h in enumerate(HORIZONS)})
                orders["side"] = orders.side.map({"long":0, "short":1})
                for scenario in ("base", "stress5"):
                    panels = corner_panels(orders, scenario)
                    for keep in (True, False):
                        keys = dict(model=arm, seed=seed, period=period, scenario=scenario,
                                    reservation="period_end" if keep else "execution_window")
                        admission = []
                        for bound, panel in zip(("lower", "upper"), panels):
                            row, trace = account(orders, panel, period, scenario, CUTS[ix], CUTS[ix+1], keep_unknown=keep)
                            trace["endpoint_status"] = orders.status.to_numpy()
                            priced = trace.status.eq("priced")
                            exact = int((priced & trace.endpoint_status.eq("unique")).sum())
                            day = 1440 * ar.MIN
                            calendar = np.arange(CUTS[ix]//day, (CUTS[ix+1]-1)//day+1)
                            daily = trace.net.groupby(trace.origin//day).sum().reindex(calendar, fill_value=0)
                            lo7, hi7 = block_interval(daily)
                            rows.append(row | keys | dict(bound=bound, exact=exact, bounded=row["priced"]-exact,
                                                         funding_valuation=FUNDING_VALUATION, lo7=lo7, hi7=hi7))
                            ledgers.append(trace.assign(**keys, bound=bound))
                            admission.append(trace.status.to_list())
                        if admission[0] != admission[1]:
                            raise ValueError(f"Capital admissions depend on endpoint prices: {keys}")
    out = EVID / (mode + "-strict-accounts.csv")
    scores = pd.DataFrame(rows)
    scores.to_csv(out, index=False)
    replay = OUT / (mode + "-strict-orders.parquet")
    pd.concat(ledgers, ignore_index=True).to_parquet(replay, index=False)
    ar.savej(EVID / (mode + "-strict.json"), dict(
        native=archive.digests if days else {}, portfolio=hashes([tape]),
        funding_valuation=FUNDING_VALUATION,
        outputs=hashes([out, status_file, replay])))
    print(scores.query("scenario=='base' and reservation=='period_end'")[
        ["model","seed","period","bound","exact","bounded","unknown","blocked","net"]].to_string(index=False), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mode", choices=("full","available","proxy","submission"), default="full")
    main(cli.parse_args().mode)
