"""Synthetic trade tapes for ordering, latency, costs, settlement and missing executions."""
from types import SimpleNamespace
import numpy as np
import pandas as pd

from paired_bracket_replay import MIN, aggregate, one


class Fixture:
    def __init__(self, ticks, missing=()):
        self.ticks=ticks
        self.missing=missing
        self.source_order=False
        self.book=self

    def segment(self, coin, minute):
        if minute in self.missing:
            return None
        rows=[(t,p) for t,p in self.ticks if t//MIN*MIN==minute]
        return (np.array([t for t,_ in rows],dtype=int),np.array([p for _,p in rows]),
                np.arange(len(rows)))

    def funding_factor(self,coin,entry,end):
        return (.02,1) if entry<4500<end else (0.,0)

    def ohlcv(self,coin,minute):
        return None


def run():
    alert=SimpleNamespace(origin=0,period="early",symbol="TEST",probability=.65)
    def test(ticks,missing=(),slip=2.5):
        return one(Fixture(ticks,missing),alert,"strict",slip)
    # An earlier price and a touch at the wrong fill price cannot count.
    long,short=test([(1000,90.),(2000,100.),(2500,100.16),(3000,100.19),(4000,103.0),
                     (5000,100.25),(6000,103.04),(7900,104.0),(8000,102.8)])
    assert (long["reason"],short["reason"])==("tp","sl")
    assert (long["trigger_ms"],short["trigger_ms"])==(6000,3000)
    assert (long["exit_ms"],short["exit_ms"])==(8000,5000)
    assert long["funding"]<0<short["funding"] and long["fees"]>0
    assert long["exit_fill"]<102.8 and short["exit_fill"]>100.25
    pair=aggregate(pd.DataFrame([long,short])).iloc[0]
    np.testing.assert_allclose(pair.net,long["net"]+short["net"])
    legs=test([(2000,100.),(4000,99.7),(6000,99.8),(7000,100.3),(9000,100.4)])
    assert [g["reason"] for g in legs]==["sl","sl"] and sum(g["net"] for g in legs)<0
    both=test([(2000,100.),(60*MIN+4100,100.)])
    assert all(g["reason"]=="timeout" and g["exit_ms"]==60*MIN+4100 for g in both)
    assert all(g["status"]=="ambiguous_entry" for g in test([(2000,100.),(2000,100.05)]))
    assert all(g["status"]=="cancelled" for g in test([(1000,100.)]))
    assert all(g["status"]=="unknown_path" for g in test([(2000,100.)],missing=[MIN]))
    incomplete=aggregate(pd.DataFrame([long,dict(short,status="unknown_funding",net=np.nan)])).iloc[0]
    assert incomplete.status=="unknown" and np.isnan(incomplete.net)
    print("Passed paired TP/SL, latency, costs, funding, timeout, ambiguity, and missing-leg checks.")


if __name__=="__main__":
    run()
