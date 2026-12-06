"""Write the earliest provable native millisecond, including warnings arriving too late."""
import json
import numpy as np
import pandas as pd
from plan import CLOCK, KEY, JOINT, OUT, frame, starting
from dataset import INF, candidates, groups, revised_catalog
from joint_replay import adjudicated


def main():
    fixes=adjudicated()
    catalog=revised_catalog(starting(),fixes)
    f=frame("outer")
    clock, group, ix=groups(f)
    early,sure,lo,episode,side,_,_=candidates(f,catalog)
    earliest=np.full(len(clock),INF)
    np.minimum.at(earliest,group,early)
    # A certain exact print at the minimum of all feasible clocks proves the time even if identities tie.
    exact=(sure<INF)&(lo==sure)&(sure==earliest[group])
    possible=(early<INF)&(early==earliest[group])
    ledger=pd.read_parquet(OUT/"clock-ledger.parquet").sort_values("origin").reset_index(drop=True)
    np.testing.assert_array_equal(clock,ledger.origin)
    old=pd.read_csv(CLOCK/"recovery-ledger.csv",dtype={"first_trade_id":"string"})
    receipts=pd.concat([old[old.accepted][KEY+["first_trade_id","source"]],
                        fixes[fixes.accepted][KEY+["first_trade_id","source"]]],ignore_index=True)
    receipts["first_trade_id"]=receipts.first_trade_id.fillna("").astype(str).str.replace(r"\.0$","",regex=True)
    starts=catalog[catalog.episode_start].merge(receipts,on=KEY,how="left",validate="one_to_one")
    e=f.loc[exact,["origin","asset"]].copy()
    e["episode"]=episode[exact]
    e["ms"]=sure[exact]
    e["direction"]=np.select([side[exact]==1,side[exact]==0],["up","down"],default="unknown")
    e=e.merge(starts[["episode","asset","first_trade_id","source"]],on=["episode","asset"],validate="many_to_one")
    roster=json.loads((JOINT.parent/"zip-extension/panel/panel.json").read_text())["asset_ids"]
    e["symbol"]=[roster[a].split(":")[-1] for a in e.asset]
    e.to_parquet(OUT/"first-time-witnesses.parquet",index=False)
    dates=e.groupby("origin")
    ledger["first_ms"]=ledger.origin.map(dates.ms.min()).astype("Int64")
    ledger["lead_ms"]=ledger.first_ms-ledger.origin-1000
    ledger["first_proved_symbols"]=ledger.origin.map(dates.symbol.agg("|".join)).fillna("")
    count=ledger.origin.map(dates.size()).fillna(0).to_numpy(int)
    maybe=np.bincount(group[ possible ],minlength=len(clock))
    ledger["first_prints"]=ledger.origin.map(e.assign(print_key=e.symbol+" "+e.direction+" "+e.first_trade_id.fillna("")).groupby("origin").print_key.agg("; ".join)).fillna("")
    ledger["clock_proof"]=np.select(
        [ledger["empty"],(count>=2),(count==1)&(maybe==1),(count==1)&(maybe>1),ledger.short,ledger.winner.ge(0)],
        ["no_new_episode","exact_time_shared_by_coins","exact_time_and_unique_coin","exact_time_possible_tie",
         "too_soon_first_time_unproved","actionable_interval_only"],default="unresolved_order_or_time")
    assert ledger.loc[ledger.short & ledger.first_ms.notna(),"lead_ms"].lt(60000).all()
    assert ledger.loc[ledger.winner.between(0,13) & ledger.first_ms.notna(),"lead_ms"].ge(60000).all()
    ledger.to_parquet(OUT/"timestamps.parquet",index=False,compression="zstd")
    extract=ledger.loc[ledger.targeted,["origin","period","winner","side","clock_proof","first_ms","lead_ms","first_prints","short","empty"]].copy()
    extract["decision_utc"]=pd.to_datetime(extract.origin+1000,unit="ms",utc=True)
    extract["first_trade_utc"]=pd.to_datetime(extract.first_ms,unit="ms",utc=True)
    picks=pd.read_parquet(OUT/"frozen-alert-replay.parquet")
    for arm,prefix in (("frozen_side_tree","incumbent"),("network","network"),("joint_tree","joint_tree")):
        m=picks[(picks.arm==arm)&picks.targeted].set_index("origin")
        m["call"]=[roster[a].split(":")[-1]+(" up" if u else " down") for a,u in zip(m.asset,m.pred_up)]
        m["verdict"]=np.select([m.joint_hit,m.could_hit],["verified_correct","undecided"],default="verified_incorrect")
        extract[prefix+"_call"]=extract.origin.map(m.call)
        extract[prefix+"_verdict"]=extract.origin.map(m.verdict)
    extract.to_csv(OUT/"target-alerts.csv",index=False)
    extract.to_csv(OUT/"target-alerts.csv.gz",index=False,compression={"method":"gzip","mtime":0})
    ledger[ledger.targeted].groupby(["period","clock_proof"]).size().rename("slots").to_csv(OUT/"timestamp-coverage.csv")
    print(ledger[ledger.targeted].clock_proof.value_counts(),flush=True)


if __name__=="__main__":
    main()
