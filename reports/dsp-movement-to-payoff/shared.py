"""Paths, immutable references and paired historical inference."""
from pathlib import Path
import hashlib
import json
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCALED = HERE.parent / "dsp-three-percent/full-history/scaled"
for path in (SCALED / "paired-trades", SCALED / "range-study"):
    sys.path.insert(0, str(path))
from range_data import ar, HORIZONS, grade

OUT = ar.RT / "movement-to-payoff"
EVID = HERE / "evidence"


def setup_dirs():
    assert ar.digest(HERE/"PROTOCOL.md") == (HERE/"PROTOCOL.sha256").read_text().strip()
    for path in (OUT, EVID):
        path.mkdir(exist_ok=True)


def block_interval(delta, seed=17):
    a = np.asarray(delta, float)
    if not len(a):
        return (np.nan, np.nan)
    rng = np.random.default_rng(seed)
    draw = (rng.integers(len(a), size=(2000, (len(a)+6)//7, 1)) + np.arange(7)) % len(a)
    return tuple(np.quantile(a[draw.reshape(2000, -1)[:, :len(a)]].sum(1), [.025, .975]))


def hashes(paths):
    return {str(p.relative_to(ROOT)): ar.digest(p) for p in paths}
