"""Repeat native Binance venue transport on the 14-contract roster."""
import numpy as np
import pandas as pd

from replay import APRIL, DEC, MAY, MAP, source
from common import DAY, MIN, months, blocks
from followup_labels import OUT
import venue

CORE_CONTRACTS = {"BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"}


def score_roster(candles, coins, output, write_coverage):
    follow = [(tag, a, b, c) for tag, a, b, c in months() if b > MAY]
    venue.SYMBOLS = [MAP[coin.rsplit(":", 1)[1]] for coin in coins]
    venue.ASSET = np.asarray([venue.COINS.index(coin) for coin in coins])
    venue.START, venue.STOP = APRIL, DEC
    venue.BASE = output
    venue.months = lambda: iter(follow)
    output.mkdir(exist_ok=True)
    candles = candles[candles.symbol.isin(venue.SYMBOLS)]
    assert set(venue.SYMBOLS) == set(candles.symbol)
    d, actual, base, delayed = venue.build(candles)
    cov = []
    for tag, a, b, c in follow:
        for i, contract in enumerate(venue.SYMBOLS):
            use = base[2][:, i] & np.isfinite(actual[:, i])
            fit = use & (d + 61*MIN < a)
            dev = use & (d >= a) & (d + 61*MIN < b)
            outer = use & (d >= b) & (d + 61*MIN < c)
            if int(fit.sum()) < 100 or int(dev.sum()) < 100:
                raise ValueError(f"{contract} insufficient chronological support in {tag}")
            cov.append(dict(contract=contract, fold=tag, fit=int(fit.sum()), inner=int(dev.sum()),
                            scored=int(outer.sum()), scheduled=int(((d >= b) & (d < c)).sum())))
    if write_coverage:
        pd.DataFrame(cov).to_csv(OUT / "venue-expanded-coverage.csv", index=False)
    venue.score(d, actual, base, delayed)
    return [r[0] for r in follow]


def main():
    candles = source(include_volume=True)
    core = [k for k in venue.COINS if MAP[k.rsplit(":",1)[1]] in CORE_CONTRACTS]
    follow = score_roster(candles, venue.COINS, OUT, write_coverage=True)
    core_dir = OUT / "venue-core-matched"
    assert follow == score_roster(candles, core, core_dir, write_coverage=False)
    core_tape = pd.read_parquet(core_dir / "venue-opportunities.parquet")

    selected = [("target_har", "zero"), ("target_tree", "zero"), ("zero", "adapted"),
                ("target_har", "target_tree"), ("vol", "zero"), ("target_har", "zero_delayed")]
    nested = pd.read_parquet(OUT / "venue-opportunities.parquet")
    old = pd.read_parquet(venue.RT / "program-closeout" / "venue-opportunities.parquet")
    old = old[old.fold.isin(follow)]
    out = []
    for name, f in [("prior_four_same_dates", old), ("core_four_same_fit_start", core_tape),
                    ("expanded_four_subgroup", nested[nested.contract.isin(CORE_CONTRACTS)]),
                    ("expanded_all_fourteen", nested)]:
        for ref, arm in selected:
            v = f.assign(gain=f["loss_" + ref] - f["loss_" + arm]).dropna(subset="gain")
            days = v.groupby(v.origin // DAY).gain.mean()
            record = dict(sample=name, ref=ref, arm=arm, gain=days.mean(), rows=len(v), days=len(days))
            out.extend(dict(record, **s) for s in blocks(days.to_numpy()))
    pd.DataFrame(out).to_csv(OUT / "venue-expanded-comparison.csv", index=False)


if __name__ == "__main__":
    main()
