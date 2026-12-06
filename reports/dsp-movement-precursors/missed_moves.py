"""Audit decision coverage, frozen ranks, and hindsight upper bounds."""
import numpy as np
import pandas as pd
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import maximum_bipartite_matching, maximum_flow

from study_common import DAY, MIN, PERIOD, OUT, PRIOR, STAGES, KEY, reference, one, capacity, CUTOFF


def theoretical(starts,cadence):
    # For inclusive [lo,hi], need decision+60s <= lo and hi < origin+5m.
    first=(starts.cross_hi.to_numpy()-PERIOD)//MIN*MIN+MIN
    slots=first[:,None]+np.arange(5)*MIN
    last=starts.cross_lo.to_numpy()-61_000
    i,j=np.where((slots<=last[:,None])&(slots%(cadence*MIN)==0))
    c=starts.iloc[i][["episode","stage","asset"]].reset_index(drop=True)
    c["origin"]=slots[i,j]
    left=c.stage.map({s:capacity.CUT[s]["start_ms"]-1000 for s in STAGES})
    right=c.stage.map({s:min(CUTOFF,capacity.CUT[s]["end_ms"]) for s in STAGES})
    return c[c.origin.ge(left)&c.origin.add(PERIOD).lt(right)].copy()


def hindsight(edges,issued):
    if edges.empty:
        return set(),set()
    # Sorted axes and CSR edges make one optimum reproducible.
    clocks=np.sort(edges.origin.unique())
    episodes=np.sort(edges.episode.unique())
    i=np.searchsorted(clocks,edges.origin)
    j=np.searchsorted(episodes,edges.episode)
    graph=coo_matrix((np.ones(len(i),dtype="int8"),(i,j)),shape=(len(clocks),len(episodes))).tocsr()
    matched=maximum_bipartite_matching(graph,perm_type="row")
    free=set(episodes[matched>=0])
    clock_days=clocks//DAY
    days=np.unique(clock_days)
    budgets=issued.groupby(issued.origin//DAY).size().reindex(days,fill_value=0).to_numpy()
    d_base=1
    t_base=d_base+len(days)
    e_base=t_base+len(clocks)
    end=e_base+len(episodes)
    d=np.searchsorted(days,clock_days)
    r=np.r_[np.zeros(len(days),int),d_base+d,t_base+i,e_base+np.arange(len(episodes))]
    c=np.r_[d_base+np.arange(len(days)),t_base+np.arange(len(clocks)),e_base+j,
            np.full(len(episodes),end)]
    caps=np.r_[budgets,np.ones(len(r)-len(days),dtype=int)]
    model=coo_matrix((caps,(r,c)),shape=(end+1,end+1)).tocsr()
    solution=maximum_flow(model,0,end)
    cap=set(episodes[np.asarray(solution.flow[e_base:end,end].todense()).ravel()>0])
    assert len(cap)==solution.flow_value<=len(free)
    return free,cap


def main():
    starts=reference().query("stage!='tune' and episode_start").copy()
    keep=["episode","origin","stage","asset","asset_name","cross_lo","cross_hi","side","high_vol",
          "burst_assets","proved_episode_start"]
    starts=starts[keep].rename(columns={"origin":"event_bucket"}).reset_index(drop=True)
    outer=pd.concat([pd.read_parquet(PRIOR/f"predictions-{s}.parquet",
        columns=KEY+["stage","offset","minute"]) for s in STAGES],ignore_index=True)
    old=pd.read_parquet(PRIOR/"alerts.parquet",columns=KEY+["status","episode","arm","rate"])
    cuts=pd.read_csv(PRIOR/"calibration.csv")
    tapes=[]
    edges=[]
    tables=[]
    for arm,cadence in (("minute",1),("five_minute",5)):
        scheduled=theoretical(starts,cadence)
        scopes=outer[outer.offset.eq(0)] if cadence==5 else outer
        ranked=scopes.sort_values(["origin","minute","asset"],ascending=[True,False,True]).copy()
        ranked["rank"]=ranked.groupby("origin",sort=False).cumcount().add(1)
        winner=ranked[ranked["rank"].eq(1)].set_index("origin").asset.rename("top_asset")
        eligible=scheduled.merge(ranked[KEY+["minute","rank"]],on=KEY,validate="many_to_one")
        eligible=eligible.join(winner,on="origin")
        bucket=capacity.key_hash(eligible)
        cut=cuts[cuts.arm.eq(arm)&cuts.rate.eq(.1)].iloc[0]
        eligible["clears_threshold"]=eligible.minute.gt(cut.threshold)|(
            eligible.minute.eq(cut.threshold)&(bucket>=int(cut.tie)))
        issued=old[old.arm.eq(arm)&old.rate.eq(.1)].copy()
        chosen=issued.set_index("origin").asset.rename("alerted_asset")
        eligible=eligible.join(chosen,on="origin")
        eligible["same_contract_alerted"]=eligible.alerted_asset.eq(eligible.asset)
        eligible["other_contract_alerted"]=eligible.alerted_asset.notna()&~eligible.same_contract_alerted
        eligible["above_but_outranked"]=eligible.clears_threshold&eligible["rank"].gt(1)
        eligible["cadence"]=cadence
        selected=set(issued.loc[issued.status.eq("catch"),"episode"])
        assert set(eligible.loc[eligible.same_contract_alerted,"episode"])==selected
        free,cap=hindsight(eligible,issued)
        assert len(cap)>=len(selected)
        tally=eligible.groupby("episode").agg(
            eligible_clocks=("origin","size"),any_clears=("clears_threshold","any"),
            any_top_rank=("rank",lambda s:s.eq(1).any()),any_other_alert=("other_contract_alerted","any"),
            any_above_outranked=("above_but_outranked","any"))
        best=eligible.sort_values(["episode","minute","origin"],ascending=[True,False,True]).drop_duplicates("episode")
        best=best.set_index("episode")[["origin","minute","rank","top_asset","alerted_asset"]].add_prefix("best_score_")
        f=starts.join(scheduled.groupby("episode").size().rename("clock_only"),on="episode")
        f=f.join(tally,on="episode").join(best,on="episode")
        for col in ("clock_only","eligible_clocks"):
            f[col]=f[col].fillna(0).astype("int16")
        for col in ("any_clears","any_top_rank","any_other_alert","any_above_outranked"):
            f[col]=f[col].eq(True)
        f["caught"]=f.episode.isin(selected)
        f["oracle_without_quota"]=f.episode.isin(free)
        f["oracle_at_quota"]=f.episode.isin(cap)
        f["cadence"]=cadence
        f["miss_reason"]=np.select(
            [f.caught,f.clock_only.eq(0),f.eligible_clocks.eq(0),~f.any_clears],
            ["caught","clock","coverage","never_cleared"],default="outranked_on_clear")
        tables.append(f)
        edges.append(eligible)
        for group,part in [("all",f),*f.groupby("asset_name"),*f.groupby("stage")]:
            n=len(part)
            time=int(part.clock_only.gt(0).sum())
            support=int(part.eligible_clocks.gt(0).sum())
            unmatched=int(part.oracle_without_quota.sum())
            constrained=int(part.oracle_at_quota.sum())
            catch=int(part.caught.sum())
            tables_row=dict(cadence=cadence,scope=group,episodes=n,clock_feasible=time,score_feasible=support,
                           oracle_uncapped=unmatched,oracle_at_realized_day_cap=constrained,caught=catch,
                           no_clock=n-time,no_score=time-support,never_cleared=int(part.miss_reason.eq("never_cleared").sum()),
                           outranked_on_clear=int(part.miss_reason.eq("outranked_on_clear").sum()),
                           any_other_alert=int(part.any_other_alert.sum()),any_top_rank=int(part.any_top_rank.sum()))
            if group=="all":
                tables_row.update(slot_collisions=support-unmatched,volume_loss=unmatched-constrained,
                                  ranking_and_threshold_loss=constrained-catch)
            tapes.append(tables_row)
        print(f"{cadence}m: {len(eligible):,} edges, {len(free):,} uncapped, {len(cap):,} capped",flush=True)
    pd.DataFrame(tapes).to_csv(OUT/"miss-summary.csv",index=False)
    pd.concat(tables,ignore_index=True).to_parquet(OUT/"miss-ledger.parquet",index=False,compression="zstd")
    pd.concat(edges,ignore_index=True).to_parquet(OUT/"miss-clock-scores.parquet",index=False,compression="zstd")


if __name__=="__main__":
    main()
