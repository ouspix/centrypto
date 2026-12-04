"""Frozen, auditable conditional-signal rules. No execution integration."""
import json
from datetime import datetime
import math
from pathlib import Path
from statistics import mean

HERE=Path(__file__).resolve().parent
CFG=json.loads((HERE/"REGISTRATION.json").read_text())
COINS=CFG["roster"]
BAR=CFG["bar_seconds"]*1000
SLOT=CFG["slot_seconds"]*1000
DAY=86400000
DELAYS=[1000*x for x in CFG["entry_seconds"]]
HOLD=CFG["hold_seconds"]*1000
LAG=CFG["decision_offset_seconds"]*1000


def epoch(key):
    return int(datetime.fromisoformat(CFG[key].replace("Z","+00:00")).timestamp()*1000)


def state(returns):
    """The latest completed return is last. None denotes unavailable history."""
    fast,medium,slow=CFG["windows"]
    if len(returns)<slow or any(x is None for x in returns[-medium:]):
        return None
    if sum(x is not None for x in returns[-slow:])<math.ceil(slow*CFG["minimum_history_fraction"]):
        return None
    floor=CFG["volatility_rms_floor_bps"]**2
    energies=[max(floor,mean(r*r for r in returns[-w:] if r is not None)) for w in (fast,medium,slow)]
    f,m,s=energies
    simple=f/s>=CFG["state_fast_slow"]
    confirm=f/m>=CFG["state_fast_medium"] and m/s>=CFG["state_medium_slow"]
    return dict(fast=f,medium=m,slow=s,fast_slow=f/s,fast_medium=f/m,medium_slow=m/s,
                simple=simple,multiscale=simple and confirm,
                drift=sum(returns[-fast:]),efficiency=abs(sum(returns[-fast:]))/max(1e-12,sum(abs(r) for r in returns[-fast:])))


def leader_signal(leader_returns,current,coin):
    if coin in CFG["leaders"] or any(x is None for x in leader_returns):
        return None
    l,r=leader_returns
    avg=(l+r)/2
    if l*r<=0 or abs(avg)<CFG["leader_abs_bps"] or current is None:
        return None
    side=1 if avg>0 else -1
    if current*side>=CFG["follower_already_moved_fraction"]*abs(avg):
        return None
    return side,abs(avg)/(1+abs(current))


def flow_signal(bucket):
    if not bucket or bucket["count"]<CFG["flow_min_trades"]:
        return None
    volume=bucket["buy"]+bucket["sell"]
    if volume<CFG["flow_min_notional_usdc"]:
        return None
    imbalance=(bucket["buy"]-bucket["sell"])/volume
    if abs(imbalance)<CFG["flow_abs_ratio"]:
        return None
    return (1 if imbalance>0 else -1),abs(imbalance)*math.sqrt(math.log1p(volume))


def book_features(q):
    if q is None:
        return None
    b,a,bs,ass=(q[k] for k in ("bid","ask","bid_size","ask_size"))
    if not all(math.isfinite(x) and x>0 for x in (b,a,bs,ass)) or a<=b:
        return None
    return dict(spread_bps=1e4*math.log(a/b),depth=min(b*bs,a*ass))


def opportunity(features):
    """For each hypothesis rank once, then apply fixed abstention rules."""
    out={}
    for name in ("leadership","flow"):
        options=[(f[name][1],coin,f[name][0],f["state"]) for coin,f in features.items()
                 if f[name] is not None and f["eligible"]]
        if options:
            score,coin,side,s=min(options,key=lambda t:(-t[0],t[1]))
            out[name]=dict(asset=coin,side=side,score=score,always=True,
                           simple=s["simple"],multiscale=s["multiscale"])
    return out


def proxy_net(side,entry,exit,slippage):
    """Quote-crossing proxy with linear arithmetic, fees on actual notionals."""
    if entry is None or exit is None:
        return None
    ep=entry["ask"] if side>0 else entry["bid"]
    es=entry["ask_size"] if side>0 else entry["bid_size"]
    xp=exit["bid"] if side>0 else exit["ask"]
    xs=exit["bid_size"] if side>0 else exit["ask_size"]
    capital=CFG["fixed_notional_usdc"]
    qty=capital/ep
    if es<qty or xs<qty:
        return None
    gross=side*qty*(xp-ep)
    all_in=(CFG["fee_bps_per_leg"]+slippage)/1e4
    net=gross-all_in*qty*(ep+xp)
    return 10000*net/capital


def path_outcome(side,points):
    """Same fixed one-minute mid observations, regardless of research action."""
    if len(points)!=16 or any(x is None for x in points):
        return None
    d=[1e4*math.log(b/a) for a,b in zip(points,points[1:])]
    activity=sum(abs(x) for x in d)
    net=sum(d)
    efficiency=abs(net)/max(1e-12,activity)
    minimum=CFG["directional_min_bps"]
    expansion=net*side>=minimum and efficiency>=CFG["expansion_efficiency"]
    adverse=net*side<=-minimum and efficiency>=CFG["expansion_efficiency"]
    chop=activity>=minimum and efficiency<=CFG["chop_efficiency"]
    regime="aligned_expansion" if expansion else "opposed_expansion" if adverse else "chop" if chop else "other"
    return dict(aligned_return_bps=net*side,path_activity_bps=activity,efficiency=efficiency,regime=regime)
