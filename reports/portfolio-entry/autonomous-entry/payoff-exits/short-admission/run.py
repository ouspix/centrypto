"""Test the archived ordered gate against constant and random short admission."""

import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path
import subprocess
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "frozen-diagnostics"))

from replay_controls import (FIXED_SPEC, PRIOR, Dataset, Inputs, Market, Schedule, fixed_levels, load_model,
                             MODES, predict, replay, torch, volatility)
from payoff_data import BEGIN, TEACH, VALIDATION, paths
from payoff_history import HISTORY, MANIFEST
from payoff_models import fit_value
from autonomous_data import STORE
from autonomous_replay import CUTOFF
from settings import BAR, DAY, MINUTE, START, MARK_STOP, TEST_START, TEST_STOP, WORK, SYMBOLS
from settings import file_hash, iso, load, save_json, slug
from source_data import FUNDING, GRID

WINDOWS = {
    "teacher": (BEGIN, TEACH, VALIDATION - DAY - BAR, VALIDATION),
    "development": (BEGIN, VALIDATION, TEST_START - DAY - BAR, TEST_START),
    "final": (BEGIN, TEST_START, TEST_STOP, MARK_STOP),
}
SEEDS = range(81001, 81025)


def daily_changes(equity, begin, mark):
    minutes = np.arange(len(equity), dtype=np.int64) * MINUTE + begin
    dates = (minutes - 1).clip(min=begin) // DAY
    out = np.bincount(dates - dates[0], weights=np.diff(equity, prepend=equity[0]))
    assert np.isclose(out.sum(), equity[-1] - equity[0])
    return {iso(int((dates[0] + index) * DAY))[:10]: float(value) for index, value in enumerate(out)}


def metrics(market, trades, stats, begin, mark):
    equity, gross, inventory, _ = market.valuation(trades, begin, mark, close_book=True)
    assert not inventory
    daily = daily_changes(equity, begin, mark)
    net = np.asarray([t["net"] for t in trades])
    hold = np.asarray([t["end"] - t["entry"] for t in trades])
    size = np.asarray([t["size"] for t in trades])
    assets, months = defaultdict(float), defaultdict(float)
    for trade in trades:
        assert trade["sign"] == -1
        assets[trade["symbol"]] += trade["net"]
    for day, value in daily.items():
        months[day[:7]] += value
    np.testing.assert_allclose(net.sum(), stats["net"], rtol=0., atol=1e-7)
    wins, losses = net[net > 0], net[net < 0]
    natural = sum(t["reason"] != CUTOFF for t in trades)
    return dict(net=stats["net"], max_drawdown=stats["max_drawdown"], closes=len(net),
                natural_closes=natural, cutoff_closes=len(net)-natural, wins=len(wins),
                win_rate=float(len(wins)/len(net)) if len(net) else None,
                avg_win=float(wins.mean()) if len(wins) else None,
                avg_loss=float(losses.mean()) if len(losses) else None,
                median_holding_hours=float(np.median(hold)/60) if len(hold) else None,
                position_hours=float(hold.sum()/60), total_entry_notional=float(size.sum()),
                entry_notional_hours=float(hold @ size / 60),
                marked_gross_usd_hours=float(gross.sum()/60), mean_marked_gross=float(gross[:-1].mean()),
                missing_funding_hours=sum(t["missing_funding"] for t in trades),
                daily_marked_pnl=daily, monthly_marked_pnl=dict(months), asset_net=dict(assets),
                rejects=stats["rejects"])


def fit_gate(data, inputs, stage, cutoff, fit_report, output):
    if stage == "final":
        checksum = fit_report["models"]["ordered-neural"]["model"]
        value, exits, scale = load_model("ordered-neural", checksum)
        return value, exits, scale, {"checkpoint_sha256":checksum, "checkpoint":"results/ordered-neural.pt"}

    from payoff_models import Exits
    span = data.span(BEGIN, cutoff)
    scale = inputs.scale(span)
    value, loss = fit_value(inputs, stage, True, scale)
    reference = np.asarray(fit_report["value_losses"][stage])
    errors = np.abs(np.asarray(loss) - reference)
    # The archived recipe used the CPU research runtime.
    np.testing.assert_allclose(loss, reference, atol=5e-4, rtol=1e-4)
    output.mkdir(exist_ok=True)
    checkpoint = output / f"{stage}-value.pt"
    torch.save(dict(value=value.state_dict(), ordered=True, scale=scale, loss=loss, cutoff=iso(cutoff)),checkpoint)
    return value, Exits(True, False).eval(), scale, dict(checkpoint_sha256=file_hash(checkpoint),
           checkpoint=checkpoint.name, maximum_archived_loss_error=float(errors.max()))


def scores(inputs, span, value, exits, scale):
    schedule = Schedule(inputs.data.decisions[span])
    dist, forecasts = predict(inputs, span, value, exits, scale, False,
                              fixed_distances=fixed_levels(schedule))
    return schedule, dist, forecasts


def interval(left, right):
    delta = np.asarray(left) - right
    count = len(delta)
    rng = np.random.default_rng(8402)
    starts = rng.integers(0, count, (10000, (count + 6)//7))
    sample = ((starts[:, :, None] + np.arange(7)) % count).reshape(len(starts), -1)[:, :count]
    return dict(net_difference=float(delta.sum()),
                interval_95_usd=np.quantile(delta[sample].sum(axis=1), [.025, .975]).tolist())


def compare(books):
    results = {}
    for mode, _ in MODES:
        a, b = (books[name][mode] for name in ("gate", "constant"))
        days = list(a["daily_marked_pnl"])
        vector = lambda book: np.array([book["daily_marked_pnl"][day] for day in days])
        a_day, b_day = vector(a), vector(b)
        panels = {}
        for panel in sorted({arm.rsplit("-", 1)[0] for arm in books if arm.startswith("random-")}):
            random_books = [books[f"{panel}-{s}"][mode] for s in SEEDS]
            random_daily = np.stack([vector(z) for z in random_books])
            distribution = {}
            for name in ("net", "closes", "max_drawdown", "total_entry_notional", "marked_gross_usd_hours",
                         "mean_marked_gross", "entry_notional_hours", "win_rate"):
                values = [z[name] for z in random_books if z[name] is not None]
                distribution[name] = np.quantile(values, [0, .05, .5, .95, 1]).tolist() if values else []
            panels[panel] = dict(gate_minus_random_mean=interval(a_day, random_daily.mean(axis=0)),
                                 quantiles_0_5_50_95_100=distribution,
                                 random_seeds_beaten=sum(z["net"] < a["net"] for z in random_books),
                                 seeds=len(random_books))
        results[mode] = dict(gate_minus_constant=interval(a_day, b_day), random=panels)
    return results


def stage_run(stage, output):
    training, begin, stop, mark = WINDOWS[stage]
    data = Dataset()
    inputs, market = Inputs(data), Market()
    report = load(PRIOR / "ordered-fit.json")
    assert report["teacher_cutoffs"] == [iso(TEACH), iso(VALIDATION)] and report["final_cutoff"] == iso(TEST_START)
    model, exits, scale, provenance = fit_gate(data, inputs, stage, begin, report, output)
    schedule, exits_fixed, forecasts = scores(inputs, data.span(begin, stop), model, exits, scale)
    vol = volatility(data, data.span(begin, stop))
    positive = forecasts[:, 1].min(axis=1) > 0
    print(stage, f"{len(positive):,} opportunities and {positive.sum():,} positive shorts", flush=True)
    if stage == "final":
        past = [load(output / f"{s}.json") for s in ("teacher", "development")]
        numerator = sum(x["positive_short_decisions"] for x in past)
        denominator = sum(x["eligible_decisions"] for x in past)
        prior_fills = sum(x["books"]["gate"][mode]["closes"] for x in past for mode, _ in MODES)
    else:
        train_span = data.span(training, begin)
        train_schedule, train_levels, prior_forecasts = scores(inputs, train_span, model, exits, scale)
        train_positive = prior_forecasts[:, 1].min(axis=1) > 0
        numerator = int(train_positive.sum())
        denominator = len(train_positive)
        prior_fills = 0
        if numerator == denominator:
            train_mask = np.zeros((denominator, 2, 1), dtype="f4")
            train_mask[:, 1, 0] = train_positive
            train_vol = volatility(data, train_span)
            for mode, _ in MODES:
                stats, _, _ = replay(market, train_schedule, train_levels, train_mask, train_vol, mode, training, begin,
                                      close_book=True, record_plan=False, training_score_only=True)
                prior_fills += stats["closed"]
    rate = numerator / denominator
    if rate == 1.:
        fill_rate = prior_fills / (len(MODES) * denominator)
        panels = {"random-fill-rate": fill_rate, "random-fourfold": min(1., 4 * fill_rate)}
    else:
        panels = {"random-gate-rate": rate}
    print(stage, "pre-period random probabilities", panels, flush=True)
    admissions = {"gate": positive, "constant": np.ones(len(positive), dtype=bool)}
    for seed in SEEDS:
        draws = np.random.default_rng(seed).random(len(positive))
        admissions.update({f"{name}-{seed}":draws < chance for name, chance in panels.items()})
    books = {}
    ledger_path = output / f"{stage}-trades.jsonl.gz"
    temp = ledger_path.with_suffix(".partial")
    reference = load(HERE.parent / "frozen-diagnostics/backtest.json") if stage == "final" else None
    with temp.open("wb") as raw, gzip.GzipFile(fileobj=raw, filename="", mode="wb", mtime=0) as stream:
        for arm, admit in admissions.items():
            mask = np.zeros((len(positive), 2, 1), dtype="f4")
            mask[:, 1, 0] = admit
            books[arm] = {}
            for mode, _ in MODES:
                stats, trades, _ = replay(market, schedule, exits_fixed, mask, vol, mode, begin, mark,
                                           close_book=True, record_plan=False)
                measured = metrics(market, trades, stats, begin, mark)
                measured["admission_mask_count"] = int(admit.sum())
                books[arm][mode] = measured
                if reference is not None and arm in ("gate", "constant"):
                    label = {"gate":"ordered_tied_fixed", "constant":"constant_short_fixed"}[arm]
                    archived = reference["controls"][label]["liquidated"][mode]
                    assert len(trades) == archived["fills"] == archived["closed"]["closed"]
                    assert measured["wins"] == archived["closed"]["wins"]
                    np.testing.assert_allclose([measured[k] for k in ("net","max_drawdown")],
                                               [archived[k] for k in ("net","max_drawdown")], atol=1e-7, rtol=0.)
                    print(stage, arm, mode, len(trades), round(measured["net"], 4), "archive matched", flush=True)
                for trade in trades:
                    stream.write((json.dumps(dict(trade, arm=arm, mode=mode), allow_nan=False) + "\n").encode())
    temp.replace(ledger_path)
    print(stage, "comparison complete", flush=True)
    save_json(output / f"{stage}.json", dict(training_scope=[iso(training),iso(begin)],
              evaluation=[iso(begin),iso(stop),iso(mark)], provenance=provenance,
              eligible_decisions=len(positive), positive_short_decisions=int(positive.sum()),
              positive_long_decisions=int((forecasts[:,0].min(axis=1)>0).sum()),
              random_calibration=dict(positive=numerator, decisions=denominator, raw_gate_probability=rate,
                                      calibration_fills=prior_fills, tested_probabilities=panels),
              ledger_sha256=file_hash(ledger_path), comparisons=compare(books), books=books))


def manifest(output):
    from autonomous_data import HERE as DATA_REPORT
    from settings import OUT as PORT
    base = HERE.parent
    stack = [HERE / "protocol.md", Path(__file__), FIXED_SPEC, GRID, FUNDING, HISTORY, MANIFEST,
             STORE/"decisions.npy", STORE/"market.npy", DATA_REPORT/"dataset.json",
             DATA_REPORT/"autonomous_replay.py", PORT/"settings.py", PORT/"book.py",
             PORT/"bracket-exits/desk_replay.py", PORT/"bracket-exits/desk-mandate.json",
             PORT.parent/"three-month-replay/config.py", *(base/name for name in
             ("frozen-diagnostics/replay_controls.py","frozen-diagnostics/backtest.json",
              "payoff_replay.py","payoff_data.py","payoff_models.py","payoff_history.py","run_payoff.py")),
             PRIOR/"ordered-neural.pt", PRIOR/"ordered-fit.json"]
    for stage in ("teacher","development","final"):
        stack.extend(paths(stage))
    root = PORT.parents[1]
    assets = [WORK/"assets"/(slug(symbol)+".npz") for symbol in SYMBOLS]
    stack.extend(p for p in assets if p.is_file())
    save_json(output/"inputs.json",dict(git_head=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
              torch_version=torch.__version__, numpy_version=np.__version__,
              sources_sha256={str(path.relative_to(root)):file_hash(path) for path in stack}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=(*WINDOWS,"manifest"))
    parser.add_argument("--out", type=Path, default=HERE)
    args = parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    if args.stage == "manifest":
        manifest(args.out)
    else:
        stage_run(args.stage,args.out)


if __name__ == "__main__":
    main()
