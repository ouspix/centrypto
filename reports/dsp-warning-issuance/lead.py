"""Partial identification of the original first coin, under longer lead requirements."""
import numpy as np
import pandas as pd

from inputs import DT, KEY, LEADS, MIN, PERIOD, groups
from dataset import INF, candidates, key_of, races

BANDS = {"60to90": (60,90), "90to120": (90,120), "120plus": (120,300)}
INTERVALS = {str(n):(n,300) for n in LEADS} | BANDS


def native_truth(f, ref):
    """Preserve the original winner; possible labels bound outcomes for each fixed call."""
    clock, group, ix = groups(f)
    origin = f.origin.to_numpy()
    asset = f.asset.to_numpy(dtype=int)
    decision = origin + DT
    c, _ = races(f, ref)
    event = ref[ref.episode_start].set_index("episode",verify_integrity=True)
    lo = c.episode.map(event.cross_lo).fillna(-1).to_numpy(np.int64)
    hi = c.episode.map(event.cross_hi).fillna(-1).to_numpy(np.int64)
    known = c.winner.between(0,13).to_numpy()
    c["lead_lo_ms"] = np.where(known,lo-c.origin-DT,-1)
    c["lead_hi_ms"] = np.where(known,hi-c.origin-DT,-1)
    _, sure, _, _, _, _, _ = candidates(f,ref)
    deadlines = np.full(ix.shape, INF)
    deadlines[group,asset] = sure
    order = np.sort(deadlines,axis=1)
    rival = np.where(sure == order[group,0],order[group,1],order[group,0])
    ceiling = np.minimum(order[group,0],rival-1)
    truth = f[KEY].copy()
    possible = np.zeros((len(f),len(INTERVALS),2),dtype=bool)
    ref = ref.set_index(key_of(ref.origin,ref.asset),verify_integrity=True)
    for bucket in (0,1):
        parent = origin//PERIOD*PERIOD + bucket*PERIOD
        row = ref.reindex(key_of(parent,asset))
        scope = f[f"bucket{bucket}"].to_numpy()
        unreliable = (scope==3)|(scope==4)
        can_start = (scope>=3)&(unreliable|row.possible_episode_start.eq(True).to_numpy())
        exact = row.exact_cross.eq(True).to_numpy() & ~unreliable
        stamp = row.first_trade_hit_ms.fillna(-1).to_numpy(np.int64)
        up = row.side.eq("up").to_numpy() & ~unreliable
        down = row.side.eq("down").to_numpy() & ~unreliable
        flags = np.where(unreliable,63,row.first_hit_mask.fillna(0)).astype(int)
        for k in range(5):
            left = np.where(exact,stamp,parent+k*MIN)
            right = np.where(exact,stamp,parent+(k+1)*MIN-1)
            eligible = can_start & ((flags & (1<<k)) != 0)
            for i,(l,h) in enumerate(INTERVALS.values()):
                lower = np.maximum(left,decision+l*DT)
                upper = np.minimum.reduce([right,ceiling,decision+h*DT-1,origin+PERIOD-1])
                ok = eligible & (lower<=upper)
                possible[:,i,0] |= ok & ~up
                possible[:,i,1] |= ok & ~down
    y = c.winner.to_numpy()[group]
    side = c.side.to_numpy()[group]
    lower, upper = c.lead_lo_ms.to_numpy()[group], c.lead_hi_ms.to_numpy()[group]
    for i,(name,(l,h)) in enumerate(INTERVALS.items()):
        intersects = (upper>=l*DT)&(lower<h*DT)
        for s in (0,1):
            definite_side = (side==s)|(side<0)
            possible[y>=0,i,s] = ((y==asset)&definite_side&intersects)[y>=0]
            truth[f"possible_{name}_{s}"] = possible[:,i,s]
    return c, truth


def grade(decisions, c, truth):
    g = decisions.merge(c,on="origin",validate="many_to_one").merge(truth,on=KEY,validate="many_to_one")
    rightly_picked = g.winner.eq(g.asset)
    correct_sign = rightly_picked & g.side.eq(g.pred_side)
    for name,(l,h) in INTERVALS.items():
        g[f"hit_{name}"] = correct_sign & g.lead_lo_ms.ge(l*DT) & g.lead_hi_ms.lt(h*DT)
        g[f"could_{name}"] = np.where(g.pred_side.eq(1),g[f"possible_{name}_1"],g[f"possible_{name}_0"])
        assert (g[f"could_{name}"]|~g[f"hit_{name}"]).all()
    g["outcome"] = np.select(
        [g.hit_60,g["empty"],g.short,g.winner.between(0,13)&~rightly_picked,rightly_picked & g.side.ge(0)],
        ["correct","empty","too_soon","wrong_coin","wrong_side"],default="unresolved")
    return g.drop(columns=[n for n in g.columns if n.startswith("possible_")])
