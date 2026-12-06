"""Regression cases for timing, competing coins, alert denominators and causal inputs."""
import numpy as np
import pandas as pd
import torch

from dataset import CLOCK, KEY, MIN, OUT, PERIOD, frame, lag_features, races
from models import WarningNet, choose

T = 100 * PERIOD


def fixture(spec, missing=False):
    f = pd.DataFrame(dict(origin=[T,T],asset=[0,1],bucket0=[7,3 if missing else 7],bucket1=[0,0]))
    rows = []
    for a,(lo,hi,side) in enumerate(spec):
        mask = sum(1<<k for k in range(lo//MIN,hi//MIN+1))
        rows.append(dict(origin=T,asset=a,possible_episode_start=True,first_hit_mask=mask,
                    exact_cross=lo==hi,first_trade_hit_ms=T+lo if lo==hi else -1,side=side,
                    cross_lo=T+lo,cross_hi=T+hi,proved_episode_start=True,episode=a+1))
    return f,pd.DataFrame(rows)


def run():
    f,r = fixture([(61000,61000,"up"),(61001,61001,"down")])
    c,p = races(f,r)
    assert c.winner.iat[0]==0 and c.side.iat[0]==1 and p.possible_up.tolist()==[True,False]
    for earlier in (1000,60999):
        f,r = fixture([(61000,61000,"up"),(earlier,earlier,"down")])
        c,p = races(f,r)
        assert c.short.iat[0] and c.winner.iat[0]==14 and not p.possible_up.any()
    f,r = fixture([(61000,61000,"up"),(999,999,"down")])
    assert races(f,r)[0].winner.iat[0]==0
    f,r = fixture([(61000,61000,"up"),(61000,61000,"down")])
    c,p = races(f,r)
    assert c.winner.iat[0]==-1 and p.possible_up.iat[0] and p.possible_down.iat[1]
    f,r = fixture([(120000,179999,"up"),(120000,179999,"down")])
    assert races(f,r)[0].winner.iat[0]==-1
    f,r = fixture([(60000,119999,"up"),(120000,179999,"down")])
    assert races(f,r)[0].winner.iat[0]==-1
    f,r = fixture([(61000,61000,"unknown"),(62000,62000,"down")])
    c,p = races(f,r)
    assert c.winner.iat[0]==0 and c.side.iat[0]==-1 and p.possible_up.iat[0] and p.possible_down.iat[0]
    f,r = fixture([(61000,61000,"up")], missing=True)
    assert races(f,r)[0].winner.iat[0]==-1
    # A reset bucket can beat the current bucket or be excluded exactly at the horizon.
    f,r = fixture([(90000,90000,"up"),(61000,61000,"down")])
    f.origin = T+MIN
    f.bucket1 = 7
    r.loc[1,["origin","cross_lo","cross_hi","first_trade_hit_ms"]] = [T+PERIOD,T+PERIOD+61000,T+PERIOD+61000,T+PERIOD+61000]
    r.loc[0,"possible_episode_start"] = r.loc[0,"proved_episode_start"] = False
    f.loc[0,"bucket1"] = 2
    r.loc[1,"first_hit_mask"] = 2
    c,_ = races(f,r)
    assert c["empty"].iat[0]
    for ms,winner in ((60000,14),(59999,1)):
        r.loc[1,["cross_lo","cross_hi","first_trade_hit_ms"]] = T+PERIOD+ms
        r.loc[1,"first_hit_mask"] = 1 << (ms//MIN)
        assert races(f,r)[0].winner.iat[0]==winner
    print("Boundary, tie, short-first, ambiguous side, gap and reset cases passed.")
    log = np.arange(60*2,dtype=np.float32).reshape(60,2)
    span = log.copy()
    f = pd.DataFrame(dict(origin=[T+30*MIN],asset=[1]))
    expected = lag_features(T,log,span,f)
    log[30:] += 1234
    span[30:] *= 100
    np.testing.assert_array_equal(expected,lag_features(T,log,span,f))
    torch.manual_seed(7)
    model = WarningNet(4).eval()
    v = torch.randn(1,14,4)
    mask = torch.tensor([[True,True]+[False]*12])
    with torch.inference_mode():
        baseline = model(v,mask)[0]
        v[:,2:] += 100
        assert torch.equal(baseline,model(v,mask)[0])
        v[:,1] += 10
        assert model(v,mask)[0][0,0] != baseline[0,0]
    print("Future-price invariance, padded-peer invariance and eligible-peer dependency passed.")
    saved = pd.read_parquet(OUT/"alerts.parquet")
    assert len(saved)==5*5098 and not saved.duplicated(["arm","origin"]).any()
    assert saved.groupby(["arm","stage"]).size().unstack().eq([1703,3395]).all().all()
    both = saved.query("arm=='frozen_side_tree'").sort_values("origin")
    incumbent = pd.read_parquet(CLOCK/"replayed-alerts.parquet").query("arm=='price_all_large'").sort_values("origin")
    np.testing.assert_array_equal(both[KEY+["status"]].to_numpy(),incumbent[KEY+["status"]].to_numpy())
    assert both.status.eq("catch").sum()==2050
    for tag in ("train","tune","outer"):
        x = frame(tag)
        assert not x.duplicated(KEY).any()
        assert (x.origin%MIN==0).all()
        assert (x.origin + PERIOD < ({"train":pd.Timestamp("2026-04-01",tz="UTC"),
                    "tune":pd.Timestamp("2026-05-01",tz="UTC"),"outer":pd.Timestamp("2026-12-01 07:40",tz="UTC")}[tag]).value//1000000).all()
    assert saved.loc[saved.joint_hit,"could_hit"].all()
    assert saved.loc[saved.joint_hit,"right_coin"].all()
    net = pd.read_parquet(OUT/"net-scores.parquet")
    assert len(net)==64273 and np.isfinite(net[["net_up","net_coin"]]).all().all()
    assert net.net_up.between(0,1).all() and (net.groupby("origin").net_coin.sum()<1.00001).all()
    assert choose(np.array([.5,.5]),np.array([.8,.8]),np.array([[0,1,-1]])).item()==0
    print("Shared slots, incumbent reproduction, unique keys, partition maturity, scores and hit bounds passed.")


if __name__=="__main__":
    run()
