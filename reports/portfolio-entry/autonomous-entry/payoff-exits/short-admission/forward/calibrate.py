"""Choose random admission probabilities using historical marked exposure only."""

from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))

from run import (HERE as SHORT_REPORT, Market, Dataset, Schedule, MODES, WINDOWS, fixed_levels,
                 volatility, replay, torch, file_hash, load, save_json)

SEEDS = range(82001,82009)
TEST_SEEDS = list(range(83001,83025))
GRID = [.000125,.00025,.0005,.001,.002]


def main():
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    _, begin, stop, mark = WINDOWS["final"]
    source = SHORT_REPORT / "final.json"
    historical = load(source)
    data, market = Dataset(), Market()
    span = data.span(begin,stop)
    schedule = Schedule(data.decisions[span])
    brackets, vol = fixed_levels(schedule), volatility(data,span)
    samples = np.random.default_rng  # Share decisions across the tested rates within each seed.
    draws = [samples(seed).random(len(schedule.at)) for seed in SEEDS]

    def exposure(p,mode):
        values = []
        counts = []
        for uniform in draws:
            flags = np.zeros((len(uniform),2,1),dtype="f4")
            flags[:,1,0] = uniform < p
            _, ledger, _ = replay(market,schedule,brackets,flags,vol,mode,begin,mark,
                                  close_book=True,record_plan=False,training_score_only=True)
            _, gross, _, _ = market.valuation(ledger,begin,mark,close_book=True)
            values.append(float(gross.sum()/60))
            counts.append(len(ledger))
        return dict(rate=p, marked_gross_usd_hours=values, mean_usd_hours=float(np.mean(values)),closes=counts)

    fits = {}
    for mode,_ in MODES:
        target = historical["books"]["gate"][mode]["marked_gross_usd_hours"]
        curve = [exposure(p,mode) for p in GRID]
        means = [c["mean_usd_hours"] for c in curve]
        if not min(means) <= target <= max(means):
            raise ValueError(f"{mode} target exposure falls outside the calibration grid")
        fit = float(np.interp(target,means,GRID))
        checked = exposure(fit,mode)
        fits[mode] = dict(target_usd_hours=target, probabilities=curve, selected=checked,
                          relative_error=checked["mean_usd_hours"]/target-1)
        print(mode,target,[(c["rate"],round(c["mean_usd_hours"])) for c in curve],fit,
              checked["mean_usd_hours"],flush=True)
    save_json(HERE/"calibration.json",dict(pre_window_results_sha256=file_hash(source),
              calibration_seeds=list(SEEDS), test_seeds=TEST_SEEDS, fits=fits))


if __name__ == "__main__":
    main()
