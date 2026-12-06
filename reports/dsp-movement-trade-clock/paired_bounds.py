"""Bound gain using the same potential crossing time in both frozen policies."""
from collections import defaultdict

import numpy as np
import pandas as pd

from warning_data import MIN
from study_common import key_of

PERIOD = 5 * MIN


def interval_gain(masks, times, ticks, must):
    """Extrema for one event key, allowing no event when its start is optional."""
    endpoints = set()
    for lo, hi in ticks:
        endpoints.update((lo, hi))
    ranges = []
    for side in times:
        intervals = [(int(t + MIN + 1000), int(t + PERIOD - 1)) for t in side]
        for lo, hi in intervals:
            endpoints.update((lo, hi + 1))
        ranges.append(intervals)
    attainable = [] if must else [0]
    for t in endpoints:
        if not any(start <= t <= end for start, end in ticks):
            continue
        attainable.append(int(any(lo <= t <= hi for lo, hi in ranges[1])) -
                          int(any(lo <= t <= hi for lo, hi in ranges[0])))
    if not attainable:
        raise AssertionError(f"Mandatory event has no candidate times, mask {masks}")
    return min(attainable), max(attainable)


def paired(ref, scored, candidate, base):
    data = defaultdict(lambda: [[], []])
    for arm, i in ((base, 0), (candidate, 1)):
        f = scored[scored.arm.eq(arm)]
        for col in ("possible0", "possible1"):
            for key, t in zip(f[col], f.origin):
                if key >= 0:
                    data[int(key)][i].append(int(t))
    columns = ["first_hit_mask", "exact_cross", "first_trade_hit_ms", "proved_episode_start", "conflict"]
    indexed = ref[columns].set_index(key_of(ref.origin, ref.asset), verify_integrity=True)
    metadata = indexed.reindex(list(data))
    details = []
    for r in metadata.itertuples():
        k = r.Index
        o = (k // 14) * PERIOD
        has_row = pd.notna(r.first_hit_mask)
        mask = int(r.first_hit_mask) if has_row else 63
        if has_row and bool(r.exact_cross):
            exact = int(r.first_trade_hit_ms)
            ticks = [(exact, exact)]
        else:
            ticks = [(o + j * MIN, o + (j + 1) * MIN - 1) for j in range(5) if mask & (1 << j)]
        must = has_row and bool(r.proved_episode_start) and not bool(r.conflict) and not mask & 32
        lo, hi = interval_gain(mask, data[k], ticks, must)
        details.append(dict(bucket_key=k, lower=lo, upper=hi, mandatory=must,
                            shared_clocks=len(set(data[k][0]) & set(data[k][1]))))
    result = pd.DataFrame(details)
    return int(result.lower.sum()), int(result.upper.sum()), result
