"""Attainable gain bounds conditional on a supplied set of admissible missing outcomes."""
import numpy as np


def ratio_bound(known_sum, known_n, optional, lower):
    """Include the k smallest/largest optional contributions and check each possible k."""
    values = np.sort(np.asarray(optional, dtype=float))
    if not lower:
        values = values[::-1]
    denominator = known_n + np.arange(len(values) + 1)
    numerator = known_sum + np.r_[0., np.cumsum(values)]
    use = denominator > 0
    if not np.any(use):
        return np.nan
    candidates = numerator[use] / denominator[use]
    return float(np.min(candidates) if lower else np.max(candidates))


def bounds_per_day(groups, control, candidate, activity, outcome, name):
    """For each day return its attainable bounds and possible/mandatory membership."""
    rows = []
    for day, ix in groups:
        p, q = control[ix], candidate[ix]
        obs = outcome[ix]
        h = activity[ix]
        # A gain is comparator loss minus challenger loss. Order U, L, N, A.
        if name == "conditional":
            diff = (p-q)*(p+q)
            lo, up = diff, diff-2.*(p-q)
        else:
            # Shared three-way activity makes the quadratic part equal for N and A.
            diff = h*h*((p*p+(1-p)**2)-(q*q+(1-q)**2))
            up, lo = diff-2.*h*(p-q), diff+2.*h*(p-q)
        observed = obs >= 0
        missing = ~observed
        if name == "conditional":
            known = (obs == 0) | (obs == 1)
            known_sum = up[obs==0].sum() + lo[obs==1].sum()
            n = int(known.sum())
            low = ratio_bound(known_sum, n, np.minimum(lo, up)[missing], True)
            high = ratio_bound(known_sum, n, np.maximum(lo, up)[missing], False)
            mandatory = n > 0
        else:
            known_sum = (up[obs==0].sum() + lo[obs==1].sum() + diff[(obs>=2)].sum())
            lows = np.minimum(np.minimum(lo,up),diff)
            highs = np.maximum(np.maximum(lo,up),diff)
            low = (known_sum+lows[missing].sum()) / len(ix)
            high = (known_sum+highs[missing].sum()) / len(ix)
            n = int(observed.sum())
            mandatory = True
        rows.append(dict(day=day,known=n,unknown=int(missing.sum()),mandatory=bool(mandatory),
                         lower=low,upper=high))
    return rows


def calendar_bounds(rows):
    """When a date has no known resolved hit, the date itself can enter or drop out."""
    mandatory=[r for r in rows if r["mandatory"]]
    optional=[r for r in rows if not r["mandatory"] and np.isfinite(r["lower"])]
    output=dict(mandatory_days=len(mandatory), optional_days=len(optional),
                impossible_days=len(rows)-len(mandatory)-len(optional),
                known=sum(r["known"] for r in rows), unknown=sum(r["unknown"] for r in rows))
    for label,lower in [("lower",True),("upper",False)]:
        output[label]=ratio_bound(sum(r[label] for r in mandatory),len(mandatory),
                                  [r[label] for r in optional],lower)
    return output
