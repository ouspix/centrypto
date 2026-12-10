"""Causal barrier widths and first-touch labels on the sealed native archive."""
import json
import sys
from pathlib import Path

import numpy as np

STUDY = Path(__file__).resolve().parent
sys.path.insert(0, str(STUDY.parent))
import archive as ar

HORIZONS = (5, 10, 15, 30)
WORK = ar.RT / "five-times-period-vol"
EVIDENCE = STUDY / "evidence"
MISSING = -127


def width_series(close, horizon):
    log_price = np.log(np.where(close > 0, close, np.nan))
    returns = np.diff(log_price)
    weights = np.ones(horizon)
    squares = np.convolve(np.nan_to_num(returns)**2, weights, mode="valid")
    counts = np.convolve(np.isfinite(returns), weights, mode="valid")
    width = np.full(len(close), np.nan)
    # At origin t the last completed candle is t-1.
    width[horizon+1:] = np.where((counts[:-1] == horizon) & (squares[:-1] > 0),
                                  5 * np.sqrt(squares[:-1]), np.nan)
    return width


def first_touch(anchor, width, active, high, low, posthigh, postlow, horizon):
    """Positive = first-touch bar; nonpositive = minus observed clear bars."""
    valid = active & np.isfinite(width) & (width > 0) & (anchor > 0)
    result = np.where(valid, 0, MISSING).astype(np.int8)
    alive = valid.copy()
    upper = anchor * (1 + width)
    lower = anchor * (1 - width)
    upper -= 2 * np.spacing(upper)
    lower += 2 * np.abs(np.spacing(lower))
    good = np.isfinite(high) & np.isfinite(low) & (high >= low) & (low > 0)
    for offset in range(horizon):
        size = len(anchor) - offset
        before = alive[:size]
        observed = before & good[offset:]
        hit = (high[offset:] >= upper[:size]) | (low[offset:] <= lower[:size])
        clear = observed & ~hit
        if offset == 0:
            hit &= (posthigh >= upper) | (postlow <= lower)
        row = result[:size]
        row[observed & hit] = offset + 1
        row[clear] = -(offset + 1)
        before[:] = clear
    return result


def grade(codes, start, end):
    c = codes[start:end]
    left = np.arange(end-start, 0, -1)[:, None, None]
    known = ((c > 0) | (c == -np.asarray(HORIZONS))) & (np.abs(c) <= left)
    return np.where(known, (c >= 3).astype(np.int8), -1).astype(np.int8)


def check():
    close = np.exp(np.arange(20)*.001)
    base = width_series(close, 5)
    assert np.isnan(base[:6]).all()
    np.testing.assert_allclose(base[6:], 5*np.sqrt(5)*.001)
    changed = close.copy()
    changed[10:] *= 2
    np.testing.assert_array_equal(width_series(changed,5)[:11],base[:11])
    changed[9] = np.nan
    assert np.isnan(width_series(changed,5)[10:16]).all()
    assert np.isnan(width_series(np.ones(20),5)).all()
    a = np.full(9,100.)
    hi = np.array([100.,100.,102.,np.nan,102.,100.,100.,102.,100.])
    lo = np.where(np.isfinite(hi),100.,np.nan)
    post = hi.copy()
    post[4] = np.nan
    got = first_touch(a,np.full(9,.02),np.ones(9,bool),hi,lo,post,lo,5)
    assert got.tolist() == [3,2,1,0,0,3,2,1,-1]
    c = np.broadcast_to(got[:,None,None],(9,1,4))
    assert grade(c,0,2)[0,0,0] == -1
    assert grade(c,0,4)[0,0,0] == 1
    assert grade(c,0,4)[1,0,0] == 0
    c = np.full((30,1,4),-np.array(HORIZONS),dtype=np.int8)
    assert grade(c,0,30)[0].tolist() == [[0,0,0,0]]
    assert grade(c,0,4)[0].tolist() == [[-1]*4]


def prepare():
    check()
    WORK.mkdir(exist_ok=True)
    EVIDENCE.mkdir(exist_ok=True)
    sources = json.loads((ar.EVID / "sources.json").read_text())
    inputs = {ar.OUT / (key+".npy"): sources["derived"][key] for key in ("x","eligible","active","recent")}
    for folder, names in [(ar.DENSE,["native-available_at","native-high","native-low","native-close","origin"]),
                          (ar.LATER,["close","low","high","postlow","posthigh"])]:
        for name in names:
            path = folder / (name+".npy")
            inputs[path] = sources["inputs"][str(path.relative_to(ar.ROOT))]
    encoder = ar.HERE.parents[1] / "dsp-per-coin-warnings/evidence/per-coin.pt"
    inputs[encoder] = sources["inputs"][str(encoder.relative_to(ar.ROOT))]
    for path, expected in inputs.items():
        if ar.digest(path) != expected:
            raise ValueError(f"Sealed input changed: {path}")
    join = ar.ix(ar.MAY)
    grid = ar.read("origin",ar.DENSE)[:join]
    ready = ar.read("native-available_at",ar.DENSE)[:join]
    active = ar.read("active")
    shape = (*active.shape, len(HORIZONS))
    def target(name, dtype):
        return np.lib.format.open_memmap(WORK/(name+".npy"),mode="w+",dtype=dtype,shape=shape)
    widths, codes = target("width","float32"), target("outcome","int8")
    for coin in range(len(ar.COINS)):
        timely = (ready[:,coin] > 0) & (ready[:,coin] <= grid+ar.MIN+1000)
        def prices(name):
            older = np.where(timely, ar.read("native-"+name,ar.DENSE)[:join,coin],np.nan)
            return np.r_[older,ar.read(name,ar.LATER)[:,coin]]
        close, high, low = [prices(k) for k in ("close","high","low")]
        posthigh, postlow = [np.r_[np.full(join,np.nan),ar.read(k,ar.LATER)[:,coin]] for k in ("posthigh","postlow")]
        anchor = np.r_[np.nan,close[:-1]]
        for j,h in enumerate(HORIZONS):
            width = width_series(close,h)
            width[~active[:,coin]] = np.nan
            widths[:,coin,j] = width
            codes[:,coin,j] = first_touch(anchor,width,active[:,coin],high,low,posthigh,postlow,h)
    widths.flush()
    codes.flush()
    ar.savej(EVIDENCE/"sources.json",dict(protocol=ar.digest(STUDY/"PROTOCOL.md"),
             source_code=ar.digest(Path(__file__)), parent=ar.digest(ar.EVID/"sources.json"),
             start=int(ar.START),cutoff=int(ar.END),inputs={str(k.relative_to(ar.ROOT)):v for k,v in inputs.items()},
             derived={k:ar.digest(WORK/(k+".npy")) for k in ("width","outcome")}))
    print("Verified archive inputs, causality and first-touch fixtures; wrote four label tapes.",flush=True)


if __name__ == "__main__":
    prepare()
