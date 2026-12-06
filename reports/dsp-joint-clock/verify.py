"""Regression cases for native source validation and frozen race accounting."""
from types import SimpleNamespace
import numpy as np
import pandas as pd
from plan import JOINT, KEY, MIN, OUT, PERIOD
from adjudicate import adjudicate
from joint_replay import adjudicated


def fixtures():
    ts=100*PERIOD
    r=SimpleNamespace(origin=ts,asset=0,symbol="BTC",date="fixture",anchor_price=100,band_bp=10,
                      first_hit_mask=63,side="unknown",status="unknown")
    data=pd.DataFrame(dict(coin=["BTC"]*2,event_ms=[ts+MIN+1000,ts+MIN+1001],seq=[0,1],
        price=[101.,102.],size=[1.,2.],trade_id=[4123,4201],dex=["hyperliquid"]*2,asset_class=["perp"]*2,quote_symbol=["USDC"]*2))
    empty=np.full((5,5),np.nan)
    src=("sqd","test",data,True,None)
    a=adjudicate(r,[src],empty,None,None)
    assert a["accepted"] and a["exact_ms"]==ts+MIN+1000 and a["side"]=="up"
    a=adjudicate(r,[("partial","x",data,False,None)],empty,None,None)
    assert not a["accepted"]
    other=("independent","b",data.copy(),False,None)
    a=adjudicate(r,[("archive","a",data,False,None),other],empty,None,None)
    assert a["accepted"] and a["method"]=="two_full_native_tapes"
    invalid=data.copy();invalid.loc[1,"trade_id"]=4123
    assert not adjudicate(r,[("sqd","x",invalid,True,None)],empty,None,None)["accepted"]
    empty_src=("sqd","x",data.iloc[:0],True,None)
    assert adjudicate(r,[empty_src],empty,None,None)["exact_ms"]==-1
    r.first_hit_mask=2
    assert not adjudicate(r,[empty_src],empty,None,None)["accepted"]
    # Independent time disagreements must survive as uncertainty.
    other_data=data.copy();other_data.event_ms+=4
    a=adjudicate(r,[src,("second","z",other_data,True,None)],empty,None,None)
    assert not a["accepted"]
    # Opposite internal ordering of simultaneous qualifying prints cannot move the millisecond.
    same=data.copy()
    same["event_ms"]=ts+61000
    swapped=same.copy()
    swapped["seq"]=[1,0]
    agreed=adjudicate(r,[("sqd","a",same,True,None),("recorder","b",swapped,True,None)],empty,None,None)
    assert agreed["accepted"] and agreed["exact_ms"]==ts+61000 and agreed["first_trade_id"]=="4123|4201"
    mixed=same.copy()
    mixed.loc[1,"price"]=99
    tied=adjudicate(r,[("sqd","a",mixed,True,None)],empty,None,None)
    assert tied["accepted"] and tied["side"]=="unknown"
    from verify_joint_clock_helpers import race_examples
    race_examples()
    print("Validated unique fills, empty windows, one-source incompleteness, two-source agreement, opposing clocks, ties and timing boundaries.")


def outcomes():
    a=pd.read_parquet(OUT/"frozen-alert-replay.parquet")
    b=pd.read_parquet(JOINT/"alerts.parquet")
    arms=["origin","arm","asset","stage","pred_up","coin_score","p_up"]
    keys=["origin","arm"]
    pd.testing.assert_frame_equal(a[arms].sort_values(keys).reset_index(drop=True),
                                  b[arms].sort_values(keys).reset_index(drop=True))
    assert a.groupby("arm").size().eq(5098).all() and not a.duplicated(keys).any()
    assert a.groupby(["arm","stage"]).size().unstack().eq([1703,3395]).all().all()
    assert a.groupby("arm").targeted.sum().eq(3037).all()
    c=pd.read_parquet(OUT/"clock-ledger.parquet")
    assert len(c)==5098 and c.origin.is_unique and c.targeted.sum()==3037
    exact=c[c.winner.between(0,13)&c.exact_cross.eq(True)]
    assert exact.first_trade_hit_ms.ge(exact.origin+MIN+1000).all() and exact.first_trade_hit_ms.lt(exact.origin+PERIOD).all()
    assert a.could_hit[a.joint_hit].all()
    paired=pd.read_csv(OUT/"paired.csv")
    assert paired.lower.le(paired.joint_delta).all() and paired.upper.ge(paired.joint_delta).all()
    r=adjudicated()
    positive=r[r.accepted&r.exact_ms.ge(0)]
    assert positive.exact_ms.ge(positive.origin).all() and positive.exact_ms.lt(positive.origin+PERIOD).all()
    assert not r.duplicated(KEY).any() and len(r)==15810
    if (OUT/"timestamps.parquet").exists():
        stamps=pd.read_parquet(OUT/"timestamps.parquet")
        assert stamps.origin.is_unique and len(stamps)==5098
        extract=pd.read_csv(OUT/"target-alerts.csv.gz")
        assert len(extract)==3037 and set(extract.origin)==set(stamps.loc[stamps.targeted,"origin"])
        assert stamps.loc[stamps["empty"],"first_ms"].isna().all()
    print("All saved coin picks, sides and score bits survived; budgets, native timestamps, target counts and missingness bounds passed.")


if __name__=="__main__":
    fixtures()
    outcomes()
