"""Independent historical input-clock audit and funding arithmetic checks; no trading strategy."""
import sys
import json
from pathlib import Path
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"direction"))
from history import ARCH, MIN, CUTOFF, load_panel, features
from linear import HOUR, Settlement, funding, settled_events

OUT=Path(__file__).resolve().parents[1]/"evidence"


def check_inputs():
    p=load_panel()
    bars=pd.read_parquet(ARCH/"november-gap/boundary/dataset/bars.parquet",
                         columns=["instrument_id","timestamp","available_at","close"])
    if bars.duplicated(["instrument_id","timestamp"]).any():
        raise ValueError("ambiguous feature key")
    origin=p["origin"]
    signed,vol,reason=features(p)
    n=0
    for i,coin in enumerate(p["coins"]):
        group=bars.loc[bars.instrument_id==coin].set_index("timestamp")
        recent=group.reindex(origin-5*MIN)
        prev=group.reindex(origin-10*MIN)
        mask=(recent.available_at.to_numpy()<=p["times"]) & (prev.available_at.to_numpy()<=p["times"])
        np.testing.assert_array_equal(mask,p["observed"][:,i,0])
        raw_return=np.log(recent.close.to_numpy()[mask]/prev.close.to_numpy()[mask]).astype("float32")
        np.testing.assert_array_equal(raw_return,p["values"][mask,i,0])
        n+=int(mask.sum())
    ref=np.load(ARCH/"zip-extension/vol.npy",mmap_mode="r")
    ok=reason==0
    diff=np.abs(vol[ok]-ref[ok])
    np.testing.assert_allclose(vol[ok],ref[ok],rtol=3e-5,atol=.00005)
    return dict(permanent_contracts=len(p["coins"]),panel_steps=len(origin),verified_signed_returns=n,
                reconstructed_bars_sha_required=True,eligible_volatility_checks=int(ok.sum()),
                largest_volatility_difference_bp=float(diff.max()))


def check_settlements():
    # Hourly context oracle is a historical valuation proxy for the seconds surrounding
    # settlement. The rate is the settled venue rate. This checks cashflow units and sign.
    f=pd.read_parquet(ARCH/"crypto-roster-14/dataset/funding.parquet")
    f=f.loc[f.timestamp.between(1763424000000,CUTOFF)].copy()
    f["slot"]=f.timestamp//HOUR*HOUR
    assert not f.duplicated(["instrument_id","slot"]).any()
    assert ((f.timestamp-f.slot)<1000).all()
    raw_paths=sorted((ARCH/"public-history/raw/interest").glob("*.parquet"))+sorted((ARCH/"crypto-roster-14/raw/interest-extension").glob("*.parquet"))
    # Select a 2026 UTC hour present in both immutable source files for a mechanical check.
    p=next(x for x in raw_paths if x.name=="2026-09.parquet")
    ctx=pd.read_parquet(p,columns=["timestamp","coin","dex","oracle_price"],filters=[("coin","==","BTC")])
    ctx=ctx.loc[ctx.dex=="",:].copy()
    ctx["slot"]=ctx.timestamp.astype("datetime64[ms, UTC]").astype("int64")
    coin="hyperliquid:mainnet:perp:BTC"
    row=f.loc[f.instrument_id==coin].merge(ctx,on="slot",suffixes=("","_ctx"),validate="one_to_one").sort_values("slot").iloc[0]
    ev=Settlement(int(row.timestamp),float(row.rate),float(row.oracle_price))
    table=settled_events([ev])
    unit=0.01
    cash=funding(int(row.slot)-5*MIN,int(row.slot)+55*MIN,unit,table)
    assert np.isclose(cash,-unit*ev.oracle*ev.rate) and funding(int(row.slot)-5*MIN,int(row.slot)+55*MIN,-unit,table)==-cash
    return dict(checked_rate_events=len(f),max_observed_hour_offset_ms=int((f.timestamp-f.slot).max()),
        coin=coin,nominal_hour_ms=int(row.slot),event_ms=ev.event,settled_rate=ev.rate,
        nominal_hour_oracle_proxy=ev.oracle,signed_contracts=unit,long_funding_cash=cash,short_funding_cash=-cash,
        rate_source="crypto-roster-14/dataset/funding.parquet",oracle_proxy_source=str(p.relative_to(ARCH)),
        description="Accounting identity using historical rate and hourly oracle snapshot, independent of directional performance.")


if __name__=="__main__":
    result={"input_clock":check_inputs(),"funding_arithmetic":check_settlements()}
    (OUT/"archive-checks.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2))
